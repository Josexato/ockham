"""Los trabajos: pedirlos, seguirlos y ejecutarlos.

El pedido se anota y se responde de inmediato; un ciclo aparte toma los trabajos de la cola de a uno. Todo el estado
vive en la base de datos, así que un reinicio del servicio no pierde la cola.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .adaptadores import Adaptador
from .archivos import ArchivosDeTrabajo, Storage, comprobar_entrada
from .errores import Problema
from .recetas import Receta

registro = logging.getLogger("ockham.trabajos")

FINALES = ("succeeded", "failed", "cancelled", "timed_out")
COLUMNAS = (
    "id, usuario, receta, parametros, entradas, huella, estado, motivo, resultado, "
    "creado, actualizado, empezado, terminado"
)


def huella(receta: str, parametros: dict[str, Any], entradas: list[str]) -> str:
    """Resumen del pedido: el mismo pedido da siempre la misma huella."""
    texto = json.dumps(
        {"receta": receta, "parametros": parametros, "entradas": entradas}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(texto.encode()).hexdigest()


def publico(fila: dict[str, Any]) -> dict[str, Any]:
    """Un trabajo tal como lo ve la app."""

    def fecha(valor: datetime | None) -> str | None:
        return valor.isoformat() if valor else None

    return {
        "id": str(fila["id"]),
        "receta": fila["receta"],
        "estado": fila["estado"],
        "terminado": fila["estado"] in FINALES,
        "motivo": fila["motivo"],
        "parametros": fila["parametros"],
        "entradas": fila["entradas"],
        "resultado": fila["resultado"],
        "creado": fecha(fila["creado"]),
        "empezado": fecha(fila["empezado"]),
        "finalizado": fecha(fila["terminado"]),
    }


class Trabajos:
    def __init__(
        self,
        base: AsyncConnectionPool,
        storage: Storage,
        recetas: dict[str, Receta],
        adaptadores: dict[str, Adaptador],
    ) -> None:
        self.base = base
        self.storage = storage
        self.recetas = recetas
        self.adaptadores = adaptadores

    async def anotar(self, accion: str, usuario: UUID | None, trabajo: UUID | None, datos: dict[str, Any]) -> None:
        async with self.base.connection() as con:
            await con.execute(
                "insert into ockham.auditoria (usuario, accion, trabajo, datos) values (%s, %s, %s, %s)",
                (usuario, accion, trabajo, Jsonb(datos)),
            )

    # ------------------------------------------------------------------ lo que pide la app

    async def pedir(
        self,
        usuario: UUID,
        limite_dia: int,
        id: UUID,
        receta: Receta,
        parametros: dict[str, Any],
        entradas: list[str],
    ) -> tuple[dict[str, Any], bool]:
        """Anota un trabajo. Devuelve el trabajo y si es nuevo. Repetir el mismo pedido devuelve el que ya existe."""
        receta.comprobar(parametros, entradas)
        for ruta in entradas:
            comprobar_entrada(usuario, ruta)
        marca = huella(receta.nombre, parametros, entradas)

        existente = await self.ver(usuario, id, de_cualquiera=True)
        if existente is not None:
            if existente["usuario"] != usuario or existente["huella"] != marca:
                raise Problema(
                    409,
                    "Ese identificador ya se usó para otro pedido",
                    "Hay que generar un identificador nuevo.",
                )
            return existente, False

        for ruta in entradas:
            if not await self.storage.existe(ruta):
                raise Problema(
                    422,
                    "Falta un archivo de entrada",
                    f"No está en el servidor: {ruta}. Hay que subirlo antes.",
                )

        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "select count(*) as n from ockham.trabajos where usuario = %s and creado > now() - interval '1 day'",
                (usuario,),
            )
            hoy = await cur.fetchone()
            if hoy is not None and hoy["n"] >= limite_dia:
                raise Problema(
                    429, "Llegaste al límite de trabajos por día", f"El límite de tu perfil es {limite_dia}."
                )
            await cur.execute(
                f"""insert into ockham.trabajos (id, usuario, receta, parametros, entradas, huella, estado)
                    values (%s, %s, %s, %s, %s, %s, 'queued')
                    on conflict (id) do nothing returning {COLUMNAS}""",  # noqa: S608 - sólo nombres de columnas fijos
                (id, usuario, receta.nombre, Jsonb(parametros), Jsonb(entradas), marca),
            )
            fila = await cur.fetchone()
        if fila is None:  # otro pedido igual llegó al mismo tiempo
            return await self.pedir(usuario, limite_dia, id, receta, parametros, entradas)
        await self.anotar(
            "trabajo pedido",
            usuario,
            id,
            {"receta": receta.nombre, "parametros": parametros, "entradas": entradas},
        )
        return fila, True

    async def ver(self, usuario: UUID, id: UUID, de_cualquiera: bool = False) -> dict[str, Any] | None:
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(f"select {COLUMNAS} from ockham.trabajos where id = %s", (id,))  # noqa: S608
            fila = await cur.fetchone()
        if fila is None or (not de_cualquiera and fila["usuario"] != usuario):
            return None
        return fila

    async def listar(self, usuario: UUID, cuantos: int) -> list[dict[str, Any]]:
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"select {COLUMNAS} from ockham.trabajos where usuario = %s order by creado desc limit %s",  # noqa: S608
                (usuario, cuantos),
            )
            return await cur.fetchall()

    async def cancelar(self, usuario: UUID, id: UUID) -> dict[str, Any]:
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"""update ockham.trabajos set estado = 'cancelled', terminado = now(), actualizado = now(),
                           motivo = 'Cancelado por el usuario'
                    where id = %s and usuario = %s and estado = 'queued' returning {COLUMNAS}""",  # noqa: S608
                (id, usuario),
            )
            fila = await cur.fetchone()
        if fila is not None:
            await self.anotar("trabajo cancelado", usuario, id, {})
            return fila
        actual = await self.ver(usuario, id)
        if actual is None:
            raise Problema(404, "No existe ese trabajo")
        if actual["estado"] in FINALES:
            return actual
        raise Problema(
            409,
            "El trabajo ya está corriendo",
            "En esta versión sólo se cancela lo que todavía está en cola.",
        )

    # ------------------------------------------------------------------ el ciclo que ejecuta

    async def recuperar(self) -> int:
        """Al arrancar: lo que quedó a medias en este servidor se da por fallido, sin volver a lanzarlo."""
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """update ockham.trabajos set estado = 'failed', terminado = now(), actualizado = now(),
                          motivo = 'El servidor se reinició mientras el trabajo corría. Hay que pedirlo de nuevo.'
                   where estado in ('submitting', 'starting', 'running', 'collecting', 'cancelling')
                   returning id, usuario"""
            )
            filas = await cur.fetchall()
        for fila in filas:
            await self.anotar("trabajo interrumpido por reinicio", fila["usuario"], fila["id"], {})
        return len(filas)

    async def tomar(self) -> dict[str, Any] | None:
        """Saca de la cola el trabajo más viejo. Si corrieran dos copias del servicio, no tomarían el mismo."""
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"""update ockham.trabajos set estado = 'running', empezado = now(), actualizado = now()
                    where id = (select id from ockham.trabajos where estado = 'queued'
                                order by creado for update skip locked limit 1)
                    returning {COLUMNAS}"""  # noqa: S608
            )
            return await cur.fetchone()

    async def terminar(
        self, fila: dict[str, Any], estado: str, motivo: str | None, resultado: dict[str, Any] | None
    ) -> None:
        async with self.base.connection() as con:
            await con.execute(
                """update ockham.trabajos
                   set estado = %s, motivo = %s, resultado = %s, terminado = now(), actualizado = now()
                   where id = %s""",
                (estado, motivo, Jsonb(resultado) if resultado is not None else None, fila["id"]),
            )
        archivos = (resultado or {}).get("archivos", [])
        await self.anotar(
            f"trabajo {estado}",
            fila["usuario"],
            fila["id"],
            {
                "motivo": motivo,
                "salidas": [{"nombre": a["nombre"], "sha256": a["sha256"], "bytes": a["bytes"]} for a in archivos],
            },
        )

    async def correr(self, fila: dict[str, Any]) -> None:
        receta = self.recetas.get(fila["receta"])
        adaptador = self.adaptadores.get(receta.adaptador) if receta else None
        if receta is None or adaptador is None:
            await self.terminar(fila, "failed", "La receta de este trabajo ya no está disponible en el servidor.", None)
            return
        archivos = ArchivosDeTrabajo(self.storage, fila["usuario"], fila["id"], list(fila["entradas"]), receta.salidas)
        try:
            async with asyncio.timeout(receta.segundos_max):
                veredicto = await adaptador.ejecutar(receta, dict(fila["parametros"]), archivos)
            faltan = [s for s in receta.salidas if all(g["nombre"] != s for g in archivos.guardados)]
            if faltan:
                raise RuntimeError(f"el trabajo no produjo: {', '.join(faltan)}")
            await self.terminar(fila, "succeeded", None, {**veredicto, "archivos": archivos.guardados})
        except TimeoutError:
            await self.terminar(
                fila, "timed_out", f"Pasó el tiempo máximo de la receta ({receta.segundos_max} s).", None
            )
        except Problema as problema:
            await self.terminar(fila, "failed", problema.detalle or problema.titulo, None)
        except Exception:
            # El detalle queda en el registro del servidor; a la app va un texto que no revela el interior.
            registro.exception("el trabajo %s falló", fila["id"])
            await self.terminar(fila, "failed", "El trabajo falló por un error del servidor.", None)

    async def ciclo(self, pausa: float) -> None:
        interrumpidos = await self.recuperar()
        if interrumpidos:
            registro.warning(
                "%d trabajo(s) quedaron a medias en el reinicio y se marcaron como fallidos", interrumpidos
            )
        while True:
            try:
                fila = await self.tomar()
                if fila is None:
                    await asyncio.sleep(pausa)
                else:
                    await self.correr(fila)
            except asyncio.CancelledError:
                raise
            except Exception:
                registro.exception("error en el ciclo de trabajos")
                await asyncio.sleep(pausa * 5)

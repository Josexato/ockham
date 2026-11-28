"""Los trabajos: pedirlos, seguirlos y ejecutarlos.

El pedido se anota y se responde de inmediato; un ciclo aparte toma los trabajos de la cola. Todo el estado vive en
la base de datos, así que un reinicio del servicio no pierde la cola ni los trabajos que corren en una plataforma.

Un trabajo que va a una plataforma de IA cuesta plata. La regla que ordena este archivo: **un trabajo se envía a la
plataforma una sola vez**. Antes de enviarlo se anota como «submitting»; si el servicio se cae en ese instante, al
volver no lo reenvía: no puede saber si la plataforma lo recibió, y reenviarlo podría pagarlo dos veces.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .adaptadores import Adaptador, AdaptadorRemoto, Avance
from .archivos import ArchivosDeTrabajo, Storage, comprobar_entrada
from .errores import Problema
from .recetas import Receta
from .veredicto import veredicto

registro = logging.getLogger("ockham.trabajos")

FINALES = ("succeeded", "failed", "cancelled", "timed_out")
# Mientras el trabajo está en uno de estos estados, sus enlaces sirven.
CON_ENLACES = ("starting", "running")
# Lo que se le da de margen a la plataforma para arrancar, además del tiempo máximo de la receta.
MARGEN_DE_ARRANQUE = 15 * 60
COLUMNAS = (
    "id, usuario, receta, parametros, entradas, huella, estado, motivo, resultado, id_plataforma, segundos_gpu, "
    "salidas, creado, actualizado, empezado, terminado"
)


def huella(receta: str, parametros: dict[str, Any], entradas: list[str]) -> str:
    """Resumen del pedido: el mismo pedido da siempre la misma huella."""
    texto = json.dumps(
        {"receta": receta, "parametros": parametros, "entradas": entradas}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(texto.encode()).hexdigest()


def huella_de_enlace(secreto: str) -> str:
    return hashlib.sha256(secreto.encode()).hexdigest()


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
        "segundos_gpu": float(fila["segundos_gpu"]),
        "creado": fecha(fila["creado"]),
        "empezado": fecha(fila["empezado"]),
        "finalizado": fecha(fila["terminado"]),
    }


def leer_veredicto(salida: dict[str, Any] | None) -> dict[str, Any]:
    """
    El veredicto que devolvió la plataforma. Si el trabajo no lo armó con sus cuatro partes, se guarda lo que haya
    devuelto como «elegido» y se deja dicho que no explicó su resultado: no se inventa un porqué.
    """
    dato = (salida or {}).get("veredicto", salida or {})
    if isinstance(dato, dict) and isinstance(dato.get("elegido"), dict) and isinstance(dato.get("porque"), str):
        supuestos = [str(s) for s in dato.get("supuestos", []) if isinstance(s, str | int | float)]
        alternativas = [a for a in dato.get("alternativas", []) if isinstance(a, dict)]
        return veredicto(dato["elegido"], dato["porque"], supuestos, alternativas)
    return veredicto(
        dato if isinstance(dato, dict) else {},
        "El trabajo no explicó cómo llegó a este resultado.",
        ["No se declararon supuestos: conviene tomar el resultado con reserva."],
    )


class Trabajos:
    def __init__(
        self,
        base: AsyncConnectionPool,
        storage: Storage,
        recetas: dict[str, Receta],
        locales: dict[str, Adaptador],
        remotos: dict[str, AdaptadorRemoto],
        url_publica: str = "",
        a_la_vez: int = 4,
    ) -> None:
        self.base = base
        self.storage = storage
        self.recetas = recetas
        self.locales = locales
        self.remotos = remotos
        self.url_publica = url_publica
        self.a_la_vez = a_la_vez
        self.corriendo: set[asyncio.Task[None]] = set()

    async def anotar(self, accion: str, usuario: UUID | None, trabajo: UUID | None, datos: dict[str, Any]) -> None:
        async with self.base.connection() as con:
            await con.execute(
                "insert into ockham.auditoria (usuario, accion, trabajo, datos) values (%s, %s, %s, %s)",
                (usuario, accion, trabajo, Jsonb(datos)),
            )

    async def _una(self, consulta: str, valores: tuple[Any, ...]) -> dict[str, Any] | None:
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(consulta.encode(), valores)
            return await cur.fetchone()

    # ------------------------------------------------------------------ lo que pide la app

    async def pedir(
        self,
        usuario: UUID,
        perfil: dict[str, Any],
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
                    409, "Ese identificador ya se usó para otro pedido", "Hay que generar un identificador nuevo."
                )
            return existente, False

        for ruta in entradas:
            if not await self.storage.existe(ruta):
                raise Problema(
                    422, "Falta un archivo de entrada", f"No está en el servidor: {ruta}. Hay que subirlo antes."
                )

        hoy = await self._una(
            """select count(*) as trabajos, coalesce(sum(segundos_gpu), 0) as gpu from ockham.trabajos
               where usuario = %s and creado > now() - interval '1 day'""",
            (usuario,),
        )
        assert hoy is not None
        if hoy["trabajos"] >= perfil["trabajos_dia"]:
            raise Problema(
                429, "Llegaste al límite de trabajos por día", f"El límite de tu perfil es {perfil['trabajos_dia']}."
            )
        if receta.adaptador in self.remotos and hoy["gpu"] >= perfil["segundos_gpu_dia"]:
            raise Problema(
                429,
                "Llegaste al presupuesto de GPU del día",
                f"Tu perfil permite {perfil['segundos_gpu_dia']} segundos por día y ya usaste {float(hoy['gpu']):.0f}.",
            )
        fila = await self._una(
            f"""insert into ockham.trabajos (id, usuario, receta, parametros, entradas, huella, estado)
                values (%s, %s, %s, %s, %s, %s, 'queued') on conflict (id) do nothing returning {COLUMNAS}""",
            (id, usuario, receta.nombre, Jsonb(parametros), Jsonb(entradas), marca),
        )
        if fila is None:  # otro pedido igual llegó al mismo tiempo
            return await self.pedir(usuario, perfil, id, receta, parametros, entradas)
        await self.anotar(
            "trabajo pedido", usuario, id, {"receta": receta.nombre, "parametros": parametros, "entradas": entradas}
        )
        return fila, True

    async def ver(self, usuario: UUID, id: UUID, de_cualquiera: bool = False) -> dict[str, Any] | None:
        fila = await self._una(f"select {COLUMNAS} from ockham.trabajos where id = %s", (id,))
        if fila is None or (not de_cualquiera and fila["usuario"] != usuario):
            return None
        return fila

    async def listar(self, usuario: UUID, cuantos: int) -> list[dict[str, Any]]:
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"select {COLUMNAS} from ockham.trabajos where usuario = %s order by creado desc limit %s".encode(),
                (usuario, cuantos),
            )
            return await cur.fetchall()

    async def cancelar(self, usuario: UUID, id: UUID) -> dict[str, Any]:
        """Lo que está en cola se cancela en el acto; lo que corre en una plataforma se le pide cancelar a ella."""
        fila = await self._una(
            f"""update ockham.trabajos set estado = 'cancelled', terminado = now(), actualizado = now(),
                       motivo = 'Cancelado por el usuario'
                where id = %s and usuario = %s and estado = 'queued' returning {COLUMNAS}""",
            (id, usuario),
        )
        if fila is not None:
            await self.anotar("trabajo cancelado", usuario, id, {})
            return fila
        fila = await self._una(
            f"""update ockham.trabajos set estado = 'cancelling', actualizado = now()
                where id = %s and usuario = %s and estado in ('starting', 'running') and id_plataforma is not null
                returning {COLUMNAS}""",
            (id, usuario),
        )
        if fila is not None:
            await self.anotar("cancelación pedida", usuario, id, {})
            return fila
        actual = await self.ver(usuario, id)
        if actual is None:
            raise Problema(404, "No existe ese trabajo")
        if actual["estado"] in FINALES or actual["estado"] == "cancelling":
            return actual
        raise Problema(409, "El trabajo no se puede cancelar en este momento", f"Está en estado {actual['estado']}.")

    # ------------------------------------------------------------------ los enlaces de un trabajo

    async def por_enlace(self, secreto: str) -> tuple[dict[str, Any], Receta]:
        """El trabajo al que pertenece un enlace. Sólo mientras está corriendo: después, el enlace no existe."""
        fila = await self._una(
            f"select {COLUMNAS} from ockham.trabajos where enlace = %s and estado in ('starting', 'running')",
            (huella_de_enlace(secreto),),
        )
        receta = self.recetas.get(fila["receta"]) if fila else None
        if fila is None or receta is None:
            raise Problema(404, "Ese enlace no existe o ya venció")
        return fila, receta

    def entrada_por_enlace(self, fila: dict[str, Any], indice: int) -> AsyncIterator[bytes]:
        entradas = list(fila["entradas"])
        if not 0 <= indice < len(entradas):
            raise Problema(404, "El trabajo no tiene esa entrada")
        return self.storage.leer_por_partes(entradas[indice])

    async def salida_por_enlace(
        self, fila: dict[str, Any], receta: Receta, nombre: str, pedazos: AsyncIterator[bytes]
    ) -> dict[str, Any]:
        """Guarda una salida. Sólo las que la receta declara, una vez cada una, hasta su tamaño máximo."""
        if nombre not in receta.salidas:
            raise Problema(403, "La receta no declara esa salida")
        if any(s["nombre"] == nombre for s in fila["salidas"]):
            raise Problema(409, "Esa salida ya se entregó")
        ruta = f"{fila['usuario']}/resultados/{fila['id']}/{nombre}"
        guardado = {"nombre": nombre, **await self.storage.escribir_por_partes(ruta, pedazos, receta.bytes_max)}
        anotado = await self._una(
            """update ockham.trabajos set salidas = salidas || %s, actualizado = now()
               where id = %s and estado in ('starting', 'running') and not salidas @> %s returning id""",
            (Jsonb([guardado]), fila["id"], Jsonb([{"nombre": nombre}])),
        )
        if anotado is None:  # el trabajo terminó, o llegó dos veces la misma salida, mientras se subía
            raise Problema(409, "La salida llegó tarde o repetida")
        return guardado

    # ------------------------------------------------------------------ el ciclo que ejecuta

    async def recuperar(self) -> None:
        """
        Al arrancar. Lo que corría en este servidor se da por fallido. Lo que ya estaba en una plataforma se sigue
        mirando desde donde quedó. Lo que estaba a punto de enviarse no se reenvía.
        """
        async with self.base.connection() as con, con.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """update ockham.trabajos set estado = 'failed', terminado = now(), actualizado = now(), enlace = null,
                          motivo = case when estado = 'submitting'
                              then 'El servidor se reinició justo al enviar el trabajo y no se sabe si la plataforma '
                                   || 'lo recibió. '
                                   || 'Revisar antes de pedirlo de nuevo.'
                              else 'El servidor se reinició mientras el trabajo corría. Hay que pedirlo de nuevo.' end
                   where id_plataforma is null
                     and estado in ('submitting', 'starting', 'running', 'collecting', 'cancelling')
                   returning id, usuario, motivo"""
            )
            perdidos = await cur.fetchall()
            await cur.execute(
                f"""select {COLUMNAS} from ockham.trabajos
                    where id_plataforma is not null
                      and estado in ('starting', 'running', 'collecting', 'cancelling')""".encode()
            )
            en_plataforma = await cur.fetchall()
        for fila in perdidos:
            await self.anotar(
                "trabajo interrumpido por reinicio", fila["usuario"], fila["id"], {"motivo": fila["motivo"]}
            )
        for fila in en_plataforma:
            receta = self.recetas.get(fila["receta"])
            remoto = self.remotos.get(receta.adaptador) if receta else None
            if receta is None or remoto is None:
                await self.terminar(
                    fila, "failed", "La receta de este trabajo ya no está disponible en el servidor.", None
                )
            else:
                self._lanzar(self.seguir(fila, receta, remoto))
        if perdidos or en_plataforma:
            registro.warning(
                "tras el reinicio: %d trabajo(s) perdidos, %d retomados", len(perdidos), len(en_plataforma)
            )

    def _lanzar(self, tarea: Any) -> None:
        t: asyncio.Task[None] = asyncio.create_task(tarea)
        self.corriendo.add(t)
        t.add_done_callback(self.corriendo.discard)

    async def tomar(self) -> dict[str, Any] | None:
        """Saca de la cola el trabajo más viejo. Si corrieran dos copias del servicio, no tomarían el mismo."""
        return await self._una(
            f"""update ockham.trabajos set estado = 'submitting', empezado = now(), actualizado = now()
                where id = (select id from ockham.trabajos where estado = 'queued'
                            order by creado for update skip locked limit 1)
                returning {COLUMNAS}""",
            (),
        )

    async def _estado(self, fila: dict[str, Any], estado: str, segundos_gpu: float | None = None) -> None:
        async with self.base.connection() as con:
            await con.execute(
                """update ockham.trabajos
                   set estado = %s, segundos_gpu = coalesce(%s, segundos_gpu), actualizado = now()
                   where id = %s and estado not in ('cancelling', 'succeeded', 'failed', 'cancelled', 'timed_out')""",
                (estado, segundos_gpu, fila["id"]),
            )

    async def terminar(
        self,
        fila: dict[str, Any],
        estado: str,
        motivo: str | None,
        resultado: dict[str, Any] | None,
        segundos_gpu: float | None = None,
    ) -> None:
        """Cierra un trabajo. Desde este momento sus enlaces dejan de existir."""
        async with self.base.connection() as con:
            await con.execute(
                """update ockham.trabajos
                   set estado = %s, motivo = %s, resultado = %s, segundos_gpu = coalesce(%s, segundos_gpu),
                       enlace = null, terminado = now(), actualizado = now()
                   where id = %s""",
                (estado, motivo, Jsonb(resultado) if resultado is not None else None, segundos_gpu, fila["id"]),
            )
        archivos = (resultado or {}).get("archivos", [])
        await self.anotar(
            f"trabajo {estado}",
            fila["usuario"],
            fila["id"],
            {
                "motivo": motivo,
                "segundos_gpu": segundos_gpu,
                "salidas": [{"nombre": a["nombre"], "sha256": a["sha256"], "bytes": a["bytes"]} for a in archivos],
            },
        )

    async def correr(self, fila: dict[str, Any]) -> None:
        receta = self.recetas.get(fila["receta"])
        try:
            if receta is not None and receta.adaptador in self.locales:
                await self.correr_local(fila, receta, self.locales[receta.adaptador])
            elif receta is not None and receta.adaptador in self.remotos:
                await self.enviar(fila, receta, self.remotos[receta.adaptador])
            else:
                await self.terminar(
                    fila, "failed", "La receta de este trabajo ya no está disponible en el servidor.", None
                )
        except Exception:
            registro.exception("el trabajo %s falló", fila["id"])
            await self.terminar(fila, "failed", "El trabajo falló por un error del servidor.", None)

    async def correr_local(self, fila: dict[str, Any], receta: Receta, adaptador: Adaptador) -> None:
        await self._estado(fila, "running")
        archivos = ArchivosDeTrabajo(self.storage, fila["usuario"], fila["id"], list(fila["entradas"]), receta.salidas)
        try:
            async with asyncio.timeout(receta.segundos_max):
                resultado = await adaptador.ejecutar(receta, dict(fila["parametros"]), archivos)
            faltan = [s for s in receta.salidas if all(g["nombre"] != s for g in archivos.guardados)]
            if faltan:
                raise RuntimeError(f"el trabajo no produjo: {', '.join(faltan)}")
            await self.terminar(fila, "succeeded", None, {**resultado, "archivos": archivos.guardados})
        except TimeoutError:
            await self.terminar(
                fila, "timed_out", f"Pasó el tiempo máximo de la receta ({receta.segundos_max} s).", None
            )
        except Problema as problema:
            await self.terminar(fila, "failed", problema.detalle or problema.titulo, None)

    async def entrada_para_plataforma(self, fila: dict[str, Any], receta: Receta, secreto: str) -> dict[str, Any]:
        """Lo que recibe la máquina que procesa: parámetros y enlaces. Ningún archivo viaja dentro del pedido."""
        base = f"{self.url_publica}/ockham/v1/enlaces/{secreto}"
        entradas = []
        for indice, ruta in enumerate(fila["entradas"]):
            entradas.append(
                {
                    "nombre": ruta.rsplit("/", 1)[-1],
                    "url": f"{base}/entrada/{indice}",
                    "bytes": await self.storage.tamano(ruta),
                }
            )
        return {
            "ockham": 1,
            "trabajo": str(fila["id"]),
            "parametros": fila["parametros"],
            "entradas": entradas,
            "salidas": [
                {"nombre": s, "url": f"{base}/salida/{s}", "bytes_max": receta.bytes_max} for s in receta.salidas
            ],
        }

    async def enviar(self, fila: dict[str, Any], receta: Receta, remoto: AdaptadorRemoto) -> None:
        """Manda el trabajo a la plataforma. Una sola vez: si algo sale mal aquí, no se reintenta."""
        secreto = secrets.token_urlsafe(32)
        async with self.base.connection() as con:
            await con.execute(
                "update ockham.trabajos set enlace = %s where id = %s", (huella_de_enlace(secreto), fila["id"])
            )
        entrada = await self.entrada_para_plataforma(fila, receta, secreto)
        try:
            id_plataforma = await remoto.enviar(receta, entrada)
        except Exception:
            registro.exception("no se pudo enviar el trabajo %s", fila["id"])
            await self.terminar(
                fila,
                "failed",
                "No se pudo entregar el trabajo a la plataforma. No se reintenta solo, para no pagarlo dos veces: "
                "revisar en la plataforma antes de pedirlo de nuevo.",
                None,
            )
            return
        async with self.base.connection() as con:
            await con.execute(
                "update ockham.trabajos set id_plataforma = %s, estado = 'starting', actualizado = now() where id = %s",
                (id_plataforma, fila["id"]),
            )
        await self.anotar(
            "trabajo enviado a la plataforma", fila["usuario"], fila["id"], {"adaptador": receta.adaptador}
        )
        fila = {**fila, "id_plataforma": id_plataforma}
        await self.seguir(fila, receta, remoto)

    async def seguir(self, fila: dict[str, Any], receta: Receta, remoto: AdaptadorRemoto, pausa: float = 3.0) -> None:
        """Mira el trabajo en la plataforma hasta que termina, y lo cierra."""
        id_plataforma = str(fila["id_plataforma"])
        limite = asyncio.get_running_loop().time() + receta.segundos_max + MARGEN_DE_ARRANQUE
        fallas = 0
        while True:
            actual = await self._una("select estado, salidas from ockham.trabajos where id = %s", (fila["id"],))
            if actual is None or actual["estado"] in FINALES:
                return
            if actual["estado"] == "cancelling":
                try:
                    await remoto.cancelar(receta, id_plataforma)
                except Exception:
                    registro.exception("no se pudo cancelar %s en la plataforma", fila["id"])
                await self.terminar(fila, "cancelled", "Cancelado por el usuario", None)
                return
            try:
                avance: Avance = await remoto.consultar(receta, id_plataforma)
                fallas = 0
            except Exception:
                fallas += 1
                registro.warning("no se pudo consultar el trabajo %s (intento %d)", fila["id"], fallas)
                avance = Avance("starting")
            if avance.estado in ("starting", "running"):
                if asyncio.get_running_loop().time() > limite:
                    try:
                        await remoto.cancelar(receta, id_plataforma)
                    except Exception:
                        registro.exception("no se pudo cancelar %s en la plataforma", fila["id"])
                    await self.terminar(
                        fila, "timed_out", "Pasó el tiempo máximo y se le pidió a la plataforma que lo detenga.", None
                    )
                    return
                if fallas == 0 and avance.estado != actual["estado"]:
                    await self._estado(fila, avance.estado, avance.segundos_gpu or None)
                await asyncio.sleep(pausa)
                continue
            if avance.estado == "succeeded":
                await self._estado(fila, "collecting", avance.segundos_gpu)
                entregadas = (
                    await self._una("select salidas from ockham.trabajos where id = %s", (fila["id"],)) or {}
                ).get("salidas", [])
                faltan = [s for s in receta.salidas if all(e["nombre"] != s for e in entregadas)]
                if faltan:
                    await self.terminar(
                        fila,
                        "failed",
                        f"El trabajo terminó pero no entregó: {', '.join(faltan)}.",
                        None,
                        avance.segundos_gpu,
                    )
                else:
                    await self.terminar(
                        fila,
                        "succeeded",
                        None,
                        {**leer_veredicto(avance.salida), "archivos": entregadas},
                        avance.segundos_gpu,
                    )
                return
            if avance.estado == "cancelled":
                await self.terminar(fila, "cancelled", "La plataforma canceló el trabajo.", None, avance.segundos_gpu)
            elif avance.estado == "timed_out":
                await self.terminar(
                    fila, "timed_out", "La plataforma lo detuvo por pasar el tiempo máximo.", None, avance.segundos_gpu
                )
            else:
                # El detalle de la plataforma va al registro del servidor; a la app, un texto que no revela el interior.
                registro.warning("la plataforma falló el trabajo %s: %s", fila["id"], avance.error)
                motivo = "La plataforma no pudo completar el trabajo."
                if avance.error.startswith("ockham: "):  # lo escribió el propio trabajo para el usuario
                    motivo = avance.error.removeprefix("ockham: ")[:300]
                await self.terminar(fila, "failed", motivo, None, avance.segundos_gpu)
            return

    async def ciclo(self, pausa: float) -> None:
        await self.recuperar()
        while True:
            try:
                if len(self.corriendo) >= self.a_la_vez:
                    await asyncio.sleep(pausa)
                    continue
                fila = await self.tomar()
                if fila is None:
                    await asyncio.sleep(pausa)
                else:
                    self._lanzar(self.correr(fila))
            except asyncio.CancelledError:
                for tarea in self.corriendo:
                    tarea.cancel()
                raise
            except Exception:
                registro.exception("error en el ciclo de trabajos")
                await asyncio.sleep(pausa * 5)

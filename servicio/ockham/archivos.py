"""Los archivos de un trabajo: se leen y se escriben en Storage, dentro de la carpeta del usuario.

Un trabajo sólo puede leer las entradas que su dueño nombró (que están en su propia carpeta) y sólo puede escribir
las salidas que la receta declara, en resultados/<trabajo>/. El nombre de cada salida lo pone el servidor.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import UUID

import httpx

from .errores import Problema

DEPOSITO = "capturas"
RUTA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/ -]{0,300}$")


def comprobar_entrada(usuario: UUID, ruta: str) -> None:
    """Una entrada tiene que estar en la carpeta de quien pide el trabajo."""
    if not RUTA.match(ruta) or ".." in ruta or "//" in ruta or not ruta.startswith(f"{usuario}/"):
        raise Problema(422, "Archivo de entrada no permitido", "Las entradas tienen que estar en tu propia carpeta.")


class Storage:
    def __init__(self, url: str, llave: str) -> None:
        self.cliente = httpx.AsyncClient(
            base_url=url, headers={"Authorization": f"Bearer {llave}", "apikey": llave}, timeout=120
        )

    async def cerrar(self) -> None:
        await self.cliente.aclose()

    async def existe(self, ruta: str) -> bool:
        respuesta = await self.cliente.get(f"/object/info/{DEPOSITO}/{ruta}")
        return respuesta.status_code == 200

    async def leer(self, ruta: str) -> bytes:
        respuesta = await self.cliente.get(f"/object/{DEPOSITO}/{ruta}")
        if respuesta.status_code != 200:
            raise Problema(
                422,
                "No se pudo leer un archivo de entrada",
                f"{ruta}: Storage respondió {respuesta.status_code}.",
            )
        return respuesta.content

    async def escribir(self, ruta: str, contenido: bytes, tipo: str) -> None:
        respuesta = await self.cliente.post(
            f"/object/{DEPOSITO}/{ruta}",
            content=contenido,
            headers={"Content-Type": tipo, "x-upsert": "true"},
        )
        if respuesta.status_code not in (200, 201):
            raise RuntimeError(f"Storage no guardó {ruta}: {respuesta.status_code} {respuesta.text[:200]}")


class ArchivosDeTrabajo:
    """Lo que un adaptador puede hacer con archivos mientras corre un trabajo."""

    def __init__(
        self, storage: Storage, usuario: UUID, trabajo: UUID, entradas: list[str], salidas: tuple[str, ...]
    ) -> None:
        self.storage = storage
        self.usuario = usuario
        self.trabajo = trabajo
        self.entradas = entradas
        self.salidas = salidas
        self.guardados: list[dict[str, Any]] = []

    async def entrada(self, indice: int) -> bytes:
        return await self.storage.leer(self.entradas[indice])

    async def guardar(self, nombre: str, contenido: bytes, tipo: str = "application/octet-stream") -> None:
        if nombre not in self.salidas:
            raise RuntimeError(f"la receta no declara la salida {nombre}")
        if any(g["nombre"] == nombre for g in self.guardados):
            raise RuntimeError(f"la salida {nombre} ya se guardó")
        ruta = f"{self.usuario}/resultados/{self.trabajo}/{nombre}"
        await self.storage.escribir(ruta, contenido, tipo)
        self.guardados.append(
            {
                "nombre": nombre,
                "ruta": ruta,
                "bytes": len(contenido),
                "sha256": hashlib.sha256(contenido).hexdigest(),
            }
        )

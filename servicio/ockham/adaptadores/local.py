"""Adaptador «local»: tareas livianas que corren en el propio servidor.

Una receta local nombra una función de este archivo. No hay forma de hacer que el servidor ejecute otra cosa: ni
comandos ni código que venga en el pedido.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from ..archivos import ArchivosDeTrabajo
from ..recetas import Receta
from ..veredicto import veredicto

Funcion = Callable[[dict[str, Any], ArchivosDeTrabajo], Awaitable[dict[str, Any]]]


async def eco(parametros: dict[str, Any], archivos: ArchivosDeTrabajo) -> dict[str, Any]:
    """Lee el archivo de entrada y devuelve su tamaño y su huella. Sirve para probar el camino completo."""
    contenido = await archivos.entrada(0)
    datos = {
        "bytes": len(contenido),
        "sha256": hashlib.sha256(contenido).hexdigest(),
        "nota": parametros.get("nota", ""),
    }
    await archivos.guardar("informe.json", json.dumps(datos, ensure_ascii=False, indent=1).encode(), "application/json")
    return veredicto(
        elegido=datos,
        porque="Es una medición directa del archivo recibido: no hay otra explicación que comparar.",
        supuestos=[
            "El archivo que leyó el servidor es el mismo que subió el teléfono; la huella sha256 permite comprobarlo."
        ],
    )


FUNCIONES: dict[str, Funcion] = {"eco": eco}


class Local:
    async def ejecutar(self, receta: Receta, parametros: dict[str, Any], archivos: ArchivosDeTrabajo) -> dict[str, Any]:
        nombre = str(receta.ejecucion.get("funcion", ""))
        funcion = FUNCIONES.get(nombre)
        if funcion is None:
            raise RuntimeError(f"la receta {receta.nombre} nombra una función local que no existe: {nombre}")
        return await funcion(parametros, archivos)

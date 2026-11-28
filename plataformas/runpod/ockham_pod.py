"""El lado de la máquina que procesa: lo que un trabajo de Ockham hace con sus archivos.

Este archivo se copia dentro de la imagen de cada endpoint. No depende de nada fuera de la biblioteca estándar de
Python, y no conoce ninguna llave: todo lo que puede tocar le llega en el pedido, como enlaces que valen para ese
solo trabajo y dejan de existir cuando termina.

El pedido que manda Ockham (el «input» de Runpod):

    {
      "ockham": 1,
      "trabajo": "<identificador>",
      "parametros": { ... lo que eligió el usuario, ya comprobado contra la receta ... },
      "entradas": [ {"nombre": "captura.zip", "url": "https://...", "bytes": 1234} ],
      "salidas":  [ {"nombre": "modelo.glb", "url": "https://...", "bytes_max": 536870912} ]
    }

Lo que hay que devolver: {"veredicto": {"elegido": {...}, "porque": "...", "supuestos": [...], "alternativas": [...]}}

Uso, dentro de un handler de Runpod:

    def handler(evento):
        return ockham_pod.atender(evento, mi_trabajo)

    def mi_trabajo(parametros, entradas, carpeta_de_salidas):
        ...   # leer las rutas de «entradas», escribir cada salida en carpeta_de_salidas / <nombre>
        return {"elegido": {...}, "porque": "...", "supuestos": [...], "alternativas": [...]}
"""

from __future__ import annotations

import os
import re
import shutil
import ssl
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any


class Rechazo(Exception):
    """El trabajo no se pudo hacer por algo que el usuario puede entender y corregir. Su texto llega a la app."""


Trabajo = Callable[[dict[str, Any], list[Path], Path], dict[str, Any]]


def _contexto() -> ssl.SSLContext | None:
    # Sólo para probar contra un servidor de desarrollo con certificado propio. Nunca en un endpoint real.
    if os.environ.get("OCKHAM_POD_INSEGURO") == "1":
        return ssl._create_unverified_context()  # noqa: S323
    return None


def _solo_https(url: str) -> str:
    if not url.startswith("https://"):
        raise ValueError("los enlaces de un trabajo tienen que ser https")
    return url


def bajar(url: str, destino: Path) -> None:
    # _solo_https ya comprobó que la dirección es https.
    pedido = urllib.request.urlopen(_solo_https(url), timeout=600, context=_contexto())  # noqa: S310
    with pedido as respuesta, destino.open("wb") as archivo:
        shutil.copyfileobj(respuesta, archivo, 1024 * 1024)


def subir(url: str, origen: Path) -> None:
    with origen.open("rb") as archivo:
        pedido = urllib.request.Request(  # noqa: S310
            _solo_https(url),
            data=archivo,
            method="PUT",
            headers={"Content-Type": "application/octet-stream", "Content-Length": str(origen.stat().st_size)},
        )
        with urllib.request.urlopen(pedido, timeout=1800, context=_contexto()):  # noqa: S310
            pass


def atender(evento: dict[str, Any], trabajo: Trabajo) -> dict[str, Any]:
    """Baja las entradas, corre el trabajo y sube las salidas. Devuelve lo que hay que entregarle a Runpod."""
    pedido = evento["input"]
    if pedido.get("ockham") != 1:
        raise ValueError("este endpoint sólo atiende pedidos de Ockham, protocolo 1")
    with tempfile.TemporaryDirectory() as carpeta:
        entradas_dir, salidas_dir = Path(carpeta, "entradas"), Path(carpeta, "salidas")
        entradas_dir.mkdir()
        salidas_dir.mkdir()
        entradas: list[Path] = []
        for indice, entrada in enumerate(pedido["entradas"]):
            # El nombre viene de afuera: se limpia antes de usarlo como nombre de archivo.
            nombre = re.sub(r"[^A-Za-z0-9._-]", "_", str(entrada["nombre"]))[-80:] or "entrada"
            destino = entradas_dir / f"{indice}-{nombre}"
            bajar(entrada["url"], destino)
            entradas.append(destino)
        try:
            veredicto = trabajo(dict(pedido["parametros"]), entradas, salidas_dir)
        except Rechazo as rechazo:
            # Runpod da por fallido un trabajo que devuelve «error». El prefijo le dice a Ockham que este texto
            # se le puede mostrar al usuario; cualquier otro error se queda en el registro del servidor.
            return {"error": f"ockham: {rechazo}"[:400]}
        for salida in pedido["salidas"]:
            archivo = salidas_dir / str(salida["nombre"])
            if not archivo.is_file():
                raise RuntimeError(f"el trabajo no produjo la salida {salida['nombre']}")
            if archivo.stat().st_size > int(salida.get("bytes_max", archivo.stat().st_size)):
                raise RuntimeError(f"la salida {salida['nombre']} pesa más de lo que la receta permite")
            subir(salida["url"], archivo)
        return {"veredicto": veredicto}

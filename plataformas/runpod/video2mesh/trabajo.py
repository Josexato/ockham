"""El trabajo de la receta «video2mesh»: de un video alrededor de un objeto, una malla 3D.

Llama al programa `video2mesh` que ya viene en la imagen. Los parámetros llegan comprobados contra la receta y se
pasan como lista de argumentos: nunca se arma un texto para un intérprete de comandos.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ockham_pod import Rechazo

COMANDO = os.environ.get("VIDEO2MESH_COMANDO", "video2mesh")
FORMATOS = ("glb", "ply")


def argumentos(parametros: dict[str, Any], video: Path, carpeta: Path) -> list[str]:
    args = [COMANDO, str(video), "-o", str(carpeta), "--formatos", ",".join(FORMATOS), "--reiniciar"]
    for nombre, opcion in (
        ("fotogramas", "--fotogramas"),
        ("inicio", "--inicio"),
        ("fin", "--fin"),
        ("calidad", "--calidad"),
        ("radio", "--radio"),
        ("centro", "--centro"),
        ("caras", "--caras"),
        ("camara", "--camara"),
    ):
        if nombre in parametros:
            args += [opcion, str(parametros[nombre])]
    for nombre, opcion in (
        ("sin_recorte", "--sin-recorte"),
        ("quitar_plano", "--quitar-plano"),
        ("mascara", "--mascara"),
    ):
        if parametros.get(nombre) is True:
            args.append(opcion)
    return args


def video2mesh(parametros: dict[str, Any], entradas: list[Path], salidas: Path) -> dict[str, Any]:
    carpeta = salidas.parent / "malla"
    registro = salidas / "registro.txt"
    with registro.open("w", encoding="utf-8") as archivo:
        proceso = subprocess.run(  # noqa: S603 - lista de argumentos, sin intérprete
            argumentos(parametros, entradas[0], carpeta), stdout=archivo, stderr=subprocess.STDOUT, check=False
        )
    lineas = registro.read_text(encoding="utf-8", errors="replace").splitlines()
    if proceso.returncode != 0:
        errores = [linea.removeprefix("ERROR:").strip() for linea in lineas if linea.startswith("ERROR:")]
        raise Rechazo(errores[-1] if errores else "video2mesh no pudo reconstruir el objeto.")
    for formato in FORMATOS:
        shutil.copyfile(carpeta / f"malla.{formato}", salidas / f"malla.{formato}")

    elegido: dict[str, Any] = {
        "parametros": parametros,
        "archivos": {f"malla.{f}": (salidas / f"malla.{f}").stat().st_size for f in FORMATOS},
    }
    for nombre in ("crop.json", "orientacion.json"):
        try:
            elegido[nombre.removesuffix(".json")] = json.loads((carpeta / nombre).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    avisos = [linea.removeprefix("AVISO:").strip() for linea in lineas if linea.startswith("AVISO:")]
    return {
        "elegido": elegido,
        "porque": (
            "Se tomó el fotograma más nítido de cada tramo del video, se ubicaron las cámaras con COLMAP, se recortó "
            "alrededor del punto al que apuntan y se conservó la pieza más grande de la malla. El detalle de cada "
            "paso (fotogramas ubicados, nitidez) está en registro.txt."
        ),
        "supuestos": [
            "El objeto no se movió durante el video. Si se movió, el resultado puede ser otra cosa (la mesa, por "
            "ejemplo) sin que haya error.",
            "El objeto está en el centro del cuadro, tiene textura suficiente y no tiene reflejos fuertes.",
            "La malla no tiene escala real: sus unidades son arbitrarias. La base del objeto no sale, porque no se ve.",
            *[f"Aviso del proceso: {aviso}" for aviso in avisos],
        ],
        "alternativas": [],
    }

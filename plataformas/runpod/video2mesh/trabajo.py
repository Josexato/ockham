"""El trabajo de la receta «video2mesh»: de un video alrededor de un objeto, una malla 3D.

Llama al programa `video2mesh` que ya viene en la imagen. Los parámetros llegan comprobados contra la receta y se
pasan como lista de argumentos: nunca se arma un texto para un intérprete de comandos.

El veredicto se arma con lo que el propio programa dejó escrito en su registro (cuántos fotogramas ubicó, con qué
nitidez, cuántas caras quedaron). Lo que el registro no dice, no se inventa.
"""

from __future__ import annotations

import os
import re
import resource
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ockham_pod import Rechazo

COMANDO = os.environ.get("VIDEO2MESH_COMANDO", "video2mesh")
FORMATOS = ("glb", "ply")
HORA = re.compile(r"^\[\d\d:\d\d:\d\d\]\s*")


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


def leer_registro(texto: str) -> tuple[dict[str, Any], list[str], list[str]]:
    """Lo que el registro de video2mesh dice del trabajo: datos, avisos y errores. Cada línea empieza con la hora."""
    lineas = [HORA.sub("", linea).strip() for linea in texto.splitlines()]
    todo = "\n".join(lineas)
    datos: dict[str, Any] = {}

    def buscar(patron: str) -> re.Match[str] | None:
        return re.search(patron, todo)

    if m := buscar(r"Video: (\d+) fotogramas, ([\d.]+) fps, ([\d.]+) s"):
        datos["video"] = f"{m[3]} s, {m[1]} fotogramas a {m[2]} por segundo"
    if m := buscar(r"nitidez mediana ([\d.]+)"):
        datos["nitidez_mediana"] = float(m[1])
    # Si probó más de un modelo de cámara, vale el último.
    if registrados := re.findall(r"Camara (\w+): (\d+)/(\d+) fotogramas registrados", todo):
        camara, ubicados, total = registrados[-1]
        datos["fotogramas_ubicados"] = f"{ubicados} de {total}"
        datos["camara"] = camara
        datos["_ubicados"], datos["_total"] = int(ubicados), int(total)
    if m := buscar(r"Recorte esferico: (\d+) de (\d+) puntos \(radio ([\d.]+)\)"):
        datos["recorte"] = f"quedaron {m[1]} de {m[2]} puntos (radio {m[3]})"
    if m := buscar(r"Malla Poisson: (\d+) vertices, (\d+) caras"):
        datos["caras_antes_de_limpiar"] = int(m[2])
    if m := buscar(r"Conservada la pieza mas grande de (\d+)"):
        datos["piezas_sueltas_descartadas"] = int(m[1]) - 1
    if m := buscar(r"Simplificada a (\d+) caras"):
        datos["caras"] = int(m[1])
    if m := buscar(r"Listo en ([\d.]+) min"):
        datos["minutos"] = float(m[1])
    avisos = [linea.removeprefix("AVISO:").strip() for linea in lineas if linea.startswith("AVISO:")]
    errores = [linea.removeprefix("ERROR:").strip() for linea in lineas if linea.startswith("ERROR:")]
    return datos, avisos, errores


def veredicto(parametros: dict[str, Any], datos: dict[str, Any], avisos: list[str]) -> dict[str, Any]:
    ubicados, total = datos.pop("_ubicados", None), datos.pop("_total", None)
    elegido = dict(datos)
    if parametros:
        elegido["parametros_pedidos"] = parametros

    porque = (
        "Se tomó el fotograma más nítido de cada tramo del video, se ubicaron las cámaras con COLMAP, se recortó "
        "alrededor del punto al que apuntan y se conservó la pieza más grande de la malla."
    )
    if ubicados is not None and total:
        porque += f" Se pudieron ubicar {ubicados} de los {total} fotogramas."

    supuestos = [
        "El objeto no se movió durante el video. Si se movió, el resultado puede ser otra cosa (la mesa, por "
        "ejemplo) sin que haya error.",
        "El objeto está en el centro del cuadro, tiene textura suficiente y no tiene reflejos fuertes.",
        "La malla no tiene escala real: sus unidades son arbitrarias. La base del objeto no sale, porque no se ve.",
    ]
    if ubicados is not None and total and ubicados < total:
        supuestos.append(
            f"Quedaron {total - ubicados} fotogramas sin ubicar: la parte del objeto que sólo se veía en ellos "
            "puede faltar o salir peor."
        )
    supuestos += [f"Aviso del proceso: {aviso}" for aviso in avisos]

    # Lo que se pudo haber elegido distinto, para que la persona decida si vale la pena repetir.
    alternativas: list[dict[str, Any]] = []
    if not parametros.get("quitar_plano") and not parametros.get("sin_recorte"):
        alternativas.append(
            {"opcion": "Quitar la mesa o el piso", "cuando": "si la superficie de apoyo salió junto con el objeto"}
        )
    if "inicio" not in parametros and "fin" not in parametros:
        alternativas.append(
            {
                "opcion": "Usar sólo un tramo del video (inicio y fin)",
                "cuando": "si el objeto se movió en algún momento",
            }
        )
    if parametros.get("calidad", "media") in ("baja", "media"):
        alternativas.append({"opcion": "Subir la calidad", "cuando": "si falta detalle; tarda y cuesta más"})
    return {"elegido": elegido, "porque": porque, "supuestos": supuestos, "alternativas": alternativas}


def video2mesh(parametros: dict[str, Any], entradas: list[Path], salidas: Path) -> dict[str, Any]:
    carpeta = salidas.parent / "malla"
    registro = salidas / "registro.txt"
    with registro.open("w", encoding="utf-8") as archivo:
        proceso = subprocess.run(  # noqa: S603 - lista de argumentos, sin intérprete
            argumentos(parametros, entradas[0], carpeta), stdout=archivo, stderr=subprocess.STDOUT, check=False
        )
    datos, avisos, errores = leer_registro(registro.read_text(encoding="utf-8", errors="replace"))
    if proceso.returncode != 0:
        raise Rechazo(errores[-1] if errores else "video2mesh no pudo reconstruir el objeto.")
    for formato in FORMATOS:
        shutil.copyfile(carpeta / f"malla.{formato}", salidas / f"malla.{formato}")

    # Cuánto pidió el trabajo a la máquina, para saber qué endpoint hace falta.
    usado = sum(f.stat().st_size for f in carpeta.rglob("*") if f.is_file())
    datos["disco_usado_gb"] = round(usado / 1e9, 2)
    datos["memoria_maxima_gb"] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1e6, 1)
    return veredicto(parametros, datos, avisos)

"""Las recetas: qué trabajos sabe lanzar este servidor.

Una receta es un archivo JSON en la carpeta de recetas del servidor. La API no puede crearlas ni cambiarlas: un
teléfono elige una receta y manda parámetros, que se comprueban contra el esquema de la receta.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .errores import Problema

NOMBRE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


@dataclass(frozen=True)
class Receta:
    nombre: str
    titulo: str
    descripcion: str
    adaptador: str
    # Qué hace el adaptador con ella; su forma depende del adaptador.
    ejecucion: dict[str, Any]
    # Esquema JSON de los parámetros que acepta.
    parametros: dict[str, Any]
    # Cuántos archivos de entrada pide, como mínimo y como máximo.
    entradas_min: int
    entradas_max: int
    # Nombres de los archivos que produce. El trabajo no puede escribir ningún otro.
    salidas: tuple[str, ...]
    segundos_max: int
    # Tamaño máximo de cada archivo de salida, en bytes.
    bytes_max: int
    # Si la puede usar cualquier usuario del servidor sin que se le habilite una por una.
    para_todos: bool
    validador: Draft202012Validator = field(repr=False, compare=False)

    def publica(self) -> dict[str, Any]:
        """Lo que la app necesita saber de la receta. La configuración de ejecución no sale del servidor."""
        return {
            "nombre": self.nombre,
            "titulo": self.titulo,
            "descripcion": self.descripcion,
            "parametros": self.parametros,
            "entradas": {"minimo": self.entradas_min, "maximo": self.entradas_max},
            "salidas": list(self.salidas),
            "segundos_max": self.segundos_max,
        }

    def comprobar(self, parametros: dict[str, Any], entradas: list[str]) -> None:
        errores = sorted(self.validador.iter_errors(parametros), key=lambda e: list(e.path))
        if errores:
            primero = errores[0]
            donde = "/".join(str(p) for p in primero.path) or "(raíz)"
            raise Problema(422, "Los parámetros no cumplen la receta", f"{donde}: {primero.message}")
        if not self.entradas_min <= len(entradas) <= self.entradas_max:
            raise Problema(
                422,
                "La cantidad de archivos de entrada no cumple la receta",
                f"Pide entre {self.entradas_min} y {self.entradas_max}; llegaron {len(entradas)}.",
            )


def leer(archivo: Path) -> Receta:
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    nombre = str(datos["nombre"])
    if not NOMBRE.match(nombre) or archivo.stem != nombre:
        raise ValueError(f"{archivo.name}: el nombre de la receta tiene que ser el del archivo, en minúsculas")
    esquema = datos.get("parametros") or {"type": "object", "additionalProperties": False}
    Draft202012Validator.check_schema(esquema)
    salidas = tuple(str(s) for s in datos["salidas"])
    for salida in salidas:
        if not re.match(r"^[a-z0-9][a-z0-9._-]{0,60}$", salida):
            raise ValueError(f"{archivo.name}: nombre de salida no permitido: {salida}")
    entradas = datos.get("entradas", {})
    return Receta(
        nombre=nombre,
        titulo=str(datos["titulo"]),
        descripcion=str(datos.get("descripcion", "")),
        adaptador=str(datos["adaptador"]),
        ejecucion=dict(datos.get("ejecucion", {})),
        parametros=esquema,
        entradas_min=int(entradas.get("minimo", 1)),
        entradas_max=int(entradas.get("maximo", 1)),
        salidas=salidas,
        segundos_max=int(datos.get("segundos_max", 300)),
        bytes_max=int(datos.get("bytes_max_por_salida", 512 * 1024 * 1024)),
        para_todos=bool(datos.get("para_todos", False)),
        validador=Draft202012Validator(esquema),
    )


def cargar(carpeta: Path) -> dict[str, Receta]:
    """Todas las recetas de la carpeta. Una receta mal escrita impide arrancar: mejor eso que ignorarla."""
    recetas: dict[str, Receta] = {}
    for archivo in sorted(carpeta.glob("*.json")):
        receta = leer(archivo)
        recetas[receta.nombre] = receta
    return recetas

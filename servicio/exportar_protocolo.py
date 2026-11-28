"""Escribe el protocolo (OpenAPI) que publica el servicio, para guardarlo en el repositorio.

Uso:  python exportar_protocolo.py ../protocolo/openapi.json
Una prueba comprueba que el archivo guardado coincide con el que genera el código:
el protocolo no cambia sin que se vea.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ockham.app import crear


def protocolo() -> str:
    return json.dumps(crear().openapi(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(protocolo(), encoding="utf-8")

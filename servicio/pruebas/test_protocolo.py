"""El protocolo guardado en el repositorio es el que el código publica."""

from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).parent.parent
sys.path.insert(0, str(RAIZ))

from exportar_protocolo import protocolo  # noqa: E402


def test_el_protocolo_guardado_esta_al_dia() -> None:
    guardado = (RAIZ.parent / "protocolo" / "openapi.json").read_text(encoding="utf-8")
    assert guardado == protocolo(), "Cambió la API: correr exportar_protocolo.py y revisar el cambio antes de subirlo."

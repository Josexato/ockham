"""El trabajo de la receta «eco-gpu»: comprueba el camino completo sin hacer nada caro.

Baja el archivo, calcula su huella, espera si se lo piden (para poder probar la cancelación) y entrega un informe.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


def eco(parametros: dict[str, Any], entradas: list[Path], salidas: Path) -> dict[str, Any]:
    huella = hashlib.sha256()
    with entradas[0].open("rb") as archivo:
        while pedazo := archivo.read(1024 * 1024):
            huella.update(pedazo)
    time.sleep(float(parametros.get("espera_s", 0)))
    informe = {"sha256": huella.hexdigest(), "bytes": entradas[0].stat().st_size, "nota": parametros.get("nota", "")}
    (salidas / "informe.json").write_text(json.dumps(informe, ensure_ascii=False), encoding="utf-8")
    return {
        "elegido": informe,
        "porque": "La máquina de afuera bajó el archivo por su enlace, calculó su huella y entregó el informe.",
        "supuestos": ["Es una prueba del camino: no se analizó el contenido del archivo."],
        "alternativas": [],
    }

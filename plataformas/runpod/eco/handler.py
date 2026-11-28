"""Handler de Runpod para la receta «eco-gpu»."""

from __future__ import annotations

from typing import Any

import ockham_pod
import runpod
from eco import eco


def handler(evento: dict[str, Any]) -> dict[str, Any]:
    return ockham_pod.atender(evento, eco)


runpod.serverless.start({"handler": handler})

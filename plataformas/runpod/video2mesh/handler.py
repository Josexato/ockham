"""Handler de Runpod para la receta «video2mesh»."""

from __future__ import annotations

from typing import Any

import ockham_pod
import runpod
from trabajo import video2mesh


def handler(evento: dict[str, Any]) -> dict[str, Any]:
    return ockham_pod.atender(evento, video2mesh)


runpod.serverless.start({"handler": handler})

"""Adaptadores: cómo se ejecuta una receta.

Por ahora hay uno, «local», que corre en el propio servidor. Los que hablen con plataformas de IA (Runpod) tendrán
la forma enviar / estado / cancelar, porque ahí el trabajo corre en otra máquina y hay que seguirlo.
"""

from __future__ import annotations

from typing import Any, Protocol

from ..archivos import ArchivosDeTrabajo
from ..recetas import Receta


class Adaptador(Protocol):
    async def ejecutar(self, receta: Receta, parametros: dict[str, Any], archivos: ArchivosDeTrabajo) -> dict[str, Any]:
        """Corre el trabajo y devuelve su veredicto (ver ockham.veredicto)."""
        ...

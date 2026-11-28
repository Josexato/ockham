"""Adaptadores: cómo se ejecuta una receta.

Hay dos clases de adaptador:

- Los que corren **en el propio servidor** («local»): el trabajo empieza y termina dentro de una llamada.
- Los que mandan el trabajo a **una plataforma de IA** («runpod-serverless»): el trabajo corre en otra máquina, así
  que se envía, se consulta cada tanto y se puede cancelar. La máquina de afuera baja las entradas y sube las
  salidas por los enlaces del trabajo; al servidor sólo le devuelve el veredicto.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..archivos import ArchivosDeTrabajo
from ..recetas import Receta


class Adaptador(Protocol):
    async def ejecutar(self, receta: Receta, parametros: dict[str, Any], archivos: ArchivosDeTrabajo) -> dict[str, Any]:
        """Corre el trabajo y devuelve su veredicto (ver ockham.veredicto)."""
        ...


@dataclass(frozen=True)
class Avance:
    """Lo que dice la plataforma de un trabajo."""

    # starting (en cola o arrancando), running, succeeded, failed, cancelled o timed_out
    estado: str
    # Lo que devolvió el trabajo cuando terminó bien.
    salida: dict[str, Any] | None = None
    # Por qué falló, en palabras de la plataforma. No se le muestra tal cual al usuario.
    error: str = ""
    segundos_gpu: float = 0.0


class AdaptadorRemoto(Protocol):
    async def enviar(self, receta: Receta, entrada: dict[str, Any]) -> str:
        """Manda el trabajo a la plataforma y devuelve el identificador que ella le puso."""
        ...

    async def consultar(self, receta: Receta, id_plataforma: str) -> Avance: ...

    async def cancelar(self, receta: Receta, id_plataforma: str) -> None: ...

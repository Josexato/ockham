"""La forma de la respuesta de un trabajo: un criterio, no sólo un resultado.

Cuando los datos admiten varias explicaciones, el veredicto dice cuál se eligió, cuáles otras se consideraron, qué
supone cada una y por qué ganó la elegida. Quien lo lee puede revisar los supuestos y decidir distinto.
"""

from __future__ import annotations

from typing import Any


def veredicto(
    elegido: dict[str, Any],
    porque: str,
    supuestos: list[str] | None = None,
    alternativas: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    elegido:      el resultado que el trabajo propone.
    porque:       por qué ese y no otro, con los números que lo sostienen.
    supuestos:    lo que se dio por cierto para llegar a él.
    alternativas: las otras explicaciones consideradas; cada una con sus propios «supuestos» y «descartada_por».
    """
    return {
        "elegido": elegido,
        "porque": porque,
        "supuestos": list(supuestos or []),
        "alternativas": list(alternativas or []),
    }

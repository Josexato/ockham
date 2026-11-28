"""El perfil de un usuario: su rol, sus límites y qué recetas puede usar."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .recetas import Receta


async def perfil(base: AsyncConnectionPool, usuario: UUID) -> dict[str, Any]:
    """El perfil del usuario. A quien llega por primera vez con sesión válida se le crea con los valores por omisión."""
    async with base.connection() as con, con.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """insert into ockham.perfiles (usuario) values (%s) on conflict (usuario) do nothing""",
            (usuario,),
        )
        await cur.execute(
            """select usuario, rol, recetas, trabajos_dia, segundos_gpu_dia, creado
               from ockham.perfiles where usuario = %s""",
            (usuario,),
        )
        fila = await cur.fetchone()
    assert fila is not None
    return fila


def permitidas(fila: dict[str, Any], recetas: dict[str, Receta]) -> list[Receta]:
    """Las recetas que este usuario puede usar: las abiertas a todos y las que se le habilitaron a él."""
    propias = set(fila["recetas"])
    return [r for r in recetas.values() if r.para_todos or r.nombre in propias]

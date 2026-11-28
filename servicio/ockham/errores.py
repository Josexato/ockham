"""Errores con el formato estándar de problemas HTTP (RFC 9457), con un texto que la app puede mostrar."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class Problema(Exception):
    def __init__(self, estado: int, titulo: str, detalle: str = "", **extra: Any) -> None:
        super().__init__(titulo)
        self.estado = estado
        self.titulo = titulo
        self.detalle = detalle
        self.extra = extra

    def cuerpo(self) -> dict[str, Any]:
        cuerpo: dict[str, Any] = {"type": "about:blank", "title": self.titulo, "status": self.estado}
        if self.detalle:
            cuerpo["detail"] = self.detalle
        cuerpo.update(self.extra)
        return cuerpo


async def responder_problema(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, Problema)
    cabeceras = {"WWW-Authenticate": "Bearer"} if error.estado == 401 else None
    return JSONResponse(
        error.cuerpo(), status_code=error.estado, media_type="application/problem+json", headers=cabeceras
    )

"""Adaptador «runpod-serverless»: GPU que arranca cuando hay un trabajo y se cobra por segundo.

Cada instalación dice qué endpoint de Runpod ejecuta cada receta. La llave de Runpod vive sólo en este servidor: no
viaja al teléfono ni aparece en respuestas o registros.

Lo que la documentación de Runpod obliga a cuidar, y cómo se cuida aquí:

- Reintentar un envío puede crear un segundo trabajo cobrado, y no hay forma de marcarlo como repetido. Por eso
  `enviar` se llama una sola vez por trabajo y nunca se reintenta solo (lo decide ockham.trabajos).
- El tiempo máximo por omisión es de 10 minutos: se manda siempre el de la receta.
- El pedido admite pocos MB y el resultado se borra a los 30 minutos: los archivos no viajan por aquí, sino por los
  enlaces del trabajo. Por aquí sólo va y vuelve JSON chico.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..recetas import Receta
from . import Avance

# Cómo se leen los estados de Runpod.
ESTADOS = {
    "IN_QUEUE": "starting",
    "IN_PROGRESS": "running",
    "COMPLETED": "succeeded",
    "FAILED": "failed",
    "CANCELLED": "cancelled",
    "TIMED_OUT": "timed_out",
}


class Runpod:
    def __init__(
        self, url: str, llave: str, endpoints: dict[str, str], transporte: httpx.AsyncBaseTransport | None = None
    ) -> None:
        for receta, endpoint in endpoints.items():
            if not endpoint.isalnum():
                raise RuntimeError(f"el endpoint de Runpod de la receta {receta} no es válido")
        self.endpoints = endpoints
        self.cliente = httpx.AsyncClient(
            base_url=url, headers={"Authorization": f"Bearer {llave}"}, timeout=30, transport=transporte
        )

    async def cerrar(self) -> None:
        await self.cliente.aclose()

    def endpoint(self, receta: Receta) -> str:
        return self.endpoints[receta.nombre]

    async def enviar(self, receta: Receta, entrada: dict[str, Any]) -> str:
        milisegundos = receta.segundos_max * 1000
        respuesta = await self.cliente.post(
            f"/v2/{self.endpoint(receta)}/run",
            json={
                "input": entrada,
                # ttl: cuánto puede esperar en cola más correr antes de que Runpod lo descarte.
                "policy": {"executionTimeout": milisegundos, "ttl": milisegundos + 10 * 60 * 1000},
            },
        )
        if respuesta.status_code != 200:
            raise RuntimeError(f"Runpod no aceptó el trabajo: {respuesta.status_code} {respuesta.text[:300]}")
        identificador = str(respuesta.json().get("id", ""))
        if not identificador:
            raise RuntimeError("Runpod aceptó el trabajo pero no devolvió su identificador")
        return identificador

    async def consultar(self, receta: Receta, id_plataforma: str) -> Avance:
        respuesta = await self.cliente.get(f"/v2/{self.endpoint(receta)}/status/{id_plataforma}")
        if respuesta.status_code == 404:
            # Runpod olvida un trabajo cuando vence su tiempo de vida.
            return Avance("failed", error="Runpod ya no tiene el trabajo")
        if respuesta.status_code != 200:
            raise RuntimeError(f"Runpod no respondió el estado: {respuesta.status_code}")
        datos = respuesta.json()
        estado = ESTADOS.get(str(datos.get("status", "")), "starting")
        salida = datos.get("output")
        return Avance(
            estado=estado,
            salida=salida if isinstance(salida, dict) else None,
            error=str(datos.get("error", ""))[:500],
            segundos_gpu=float(datos.get("executionTime") or 0) / 1000.0,
        )

    async def cancelar(self, receta: Receta, id_plataforma: str) -> None:
        respuesta = await self.cliente.post(f"/v2/{self.endpoint(receta)}/cancel/{id_plataforma}")
        if respuesta.status_code not in (200, 404):
            raise RuntimeError(f"Runpod no aceptó la cancelación: {respuesta.status_code}")

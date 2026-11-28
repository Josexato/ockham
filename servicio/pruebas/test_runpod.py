"""El adaptador de Runpod contra respuestas armadas a mano, y el lado del pod. Sin red."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from ockham.adaptadores.runpod import Runpod
from ockham.recetas import cargar
from ockham.trabajos import leer_veredicto

RAIZ = Path(__file__).parent.parent
sys.path.insert(0, str(RAIZ.parent / "plataformas" / "runpod"))

import ockham_pod  # noqa: E402

RECETA = cargar(RAIZ / "recetas")["eco-gpu"]


def runpod(responder: Any, vistos: list[httpx.Request]) -> Runpod:
    def atender(pedido: httpx.Request) -> httpx.Response:
        vistos.append(pedido)
        respuesta: httpx.Response = responder(pedido)
        return respuesta

    return Runpod("https://api.runpod.ai", "llave-de-prueba", {"eco-gpu": "abc123"}, httpx.MockTransport(atender))


def test_enviar_manda_el_tiempo_maximo_y_la_llave() -> None:
    vistos: list[httpx.Request] = []
    r = runpod(lambda p: httpx.Response(200, json={"id": "job-1", "status": "IN_QUEUE"}), vistos)
    assert asyncio.run(r.enviar(RECETA, {"ockham": 1})) == "job-1"
    pedido = vistos[0]
    assert pedido.url.path == "/v2/abc123/run"
    assert pedido.headers["authorization"] == "Bearer llave-de-prueba"
    cuerpo = json.loads(pedido.content)
    assert cuerpo["input"] == {"ockham": 1}
    # Sin esto, Runpod corta a los 10 minutos.
    assert cuerpo["policy"]["executionTimeout"] == RECETA.segundos_max * 1000
    assert cuerpo["policy"]["ttl"] > cuerpo["policy"]["executionTimeout"]


def test_enviar_no_reintenta_si_runpod_falla() -> None:
    vistos: list[httpx.Request] = []
    r = runpod(lambda p: httpx.Response(500, text="roto"), vistos)
    with pytest.raises(RuntimeError):
        asyncio.run(r.enviar(RECETA, {}))
    assert len(vistos) == 1  # un reintento podría cobrarse dos veces


def test_consultar_traduce_los_estados() -> None:
    def con(datos: dict[str, Any], codigo: int = 200) -> Any:
        r = runpod(lambda p: httpx.Response(codigo, json=datos), [])
        return asyncio.run(r.consultar(RECETA, "job-1"))

    assert con({"status": "IN_QUEUE"}).estado == "starting"
    assert con({"status": "IN_PROGRESS"}).estado == "running"
    assert con({"status": "ALGO_NUEVO"}).estado == "starting"
    fin = con({"status": "COMPLETED", "executionTime": 4200, "output": {"veredicto": {"elegido": {}}}})
    assert fin.estado == "succeeded" and fin.segundos_gpu == 4.2 and fin.salida == {"veredicto": {"elegido": {}}}
    assert con({"status": "FAILED", "error": "sin memoria"}).error == "sin memoria"
    assert con({"status": "TIMED_OUT"}).estado == "timed_out"
    assert con({"status": "CANCELLED"}).estado == "cancelled"
    assert con({}, 404).estado == "failed"  # Runpod olvida los trabajos viejos
    with pytest.raises(RuntimeError):
        con({}, 502)  # una falla pasajera no es un estado: se vuelve a consultar


def test_un_endpoint_raro_no_se_acepta() -> None:
    with pytest.raises(RuntimeError):
        Runpod("https://api.runpod.ai", "x", {"eco-gpu": "abc/../otro"})


def test_la_receta_de_runpod_no_es_para_todos() -> None:
    assert RECETA.adaptador == "runpod-serverless" and not RECETA.para_todos
    assert RECETA.bytes_max == 1048576


def test_el_veredicto_de_la_plataforma() -> None:
    bueno = {"elegido": {"caras": 10}, "porque": "Coincide.", "supuestos": ["Quieto."], "alternativas": [{"caras": 5}]}
    assert leer_veredicto({"veredicto": bueno}) == bueno
    # Un trabajo que no explica su resultado no recibe un porqué inventado.
    pobre = leer_veredicto({"caras": 10})
    assert pobre["elegido"] == {"caras": 10} and "no explicó" in pobre["porque"] and pobre["supuestos"]
    assert leer_veredicto(None)["elegido"] == {}


def test_el_pod_solo_usa_enlaces_https_y_pedidos_de_ockham(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ockham_pod.bajar("http://ejemplo.com/a", tmp_path / "a")
    with pytest.raises(ValueError):
        ockham_pod.bajar("file:///etc/passwd", tmp_path / "a")
    with pytest.raises(ValueError):
        ockham_pod.atender({"input": {"algo": 1}}, lambda p, e, s: {})

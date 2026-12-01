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
from ockham.errores import Problema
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


def test_video2mesh_arma_los_argumentos_y_explica_sus_fallas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sys.path.insert(0, str(RAIZ.parent / "plataformas" / "runpod" / "video2mesh"))
    import trabajo

    receta = cargar(RAIZ / "recetas")["video2mesh"]
    parametros = {"fin": 72, "quitar_plano": True, "calidad": "media", "mascara": False}
    receta.comprobar(parametros, ["u/lima.mp4"])
    with pytest.raises(Problema):
        receta.comprobar({"formatos": "stl"}, ["u/lima.mp4"])  # lo que la receta no declara no pasa

    args = trabajo.argumentos(parametros, Path("/e/lima.mp4"), Path("/s/malla"))
    assert args[1:6] == ["/e/lima.mp4", "-o", "/s/malla", "--formatos", "glb,ply"]
    assert "--quitar-plano" in args and "--mascara" not in args and args[args.index("--fin") + 1] == "72"

    # Un video2mesh de mentira: escribe las mallas, o falla como falla el de verdad.
    falso = tmp_path / "video2mesh"
    falso.write_text(
        "#!/bin/sh\n"
        'if [ -n "$FALLA" ]; then echo "ERROR: Quedaron muy pocos puntos tras el recorte." >&2; exit 1; fi\n'
        'mkdir -p "$3"; echo glb > "$3/malla.glb"; echo ply > "$3/malla.ply"\n'
        'echo \'{"radio": 0.6}\' > "$3/crop.json"\n'
        'echo "[09:15:29] AVISO: menos de la mitad de los fotogramas"\n'
    )
    falso.chmod(0o755)
    monkeypatch.setattr(trabajo, "COMANDO", str(falso))
    salidas = tmp_path / "salidas"
    salidas.mkdir()
    veredicto = trabajo.video2mesh(parametros, [tmp_path / "lima.mp4"], salidas)
    assert {p.name for p in salidas.iterdir()} == set(receta.salidas)
    assert any("menos de la mitad" in s for s in veredicto["supuestos"])
    assert veredicto["elegido"]["parametros_pedidos"] == parametros
    assert veredicto["elegido"]["disco_usado_gb"] >= 0

    monkeypatch.setenv("FALLA", "1")
    with pytest.raises(ockham_pod.Rechazo, match="muy pocos puntos"):
        trabajo.video2mesh(parametros, [tmp_path / "lima.mp4"], salidas)


def test_el_veredicto_de_video2mesh_sale_de_su_registro() -> None:
    sys.path.insert(0, str(RAIZ.parent / "plataformas" / "runpod" / "video2mesh"))
    import trabajo

    # El registro de una corrida real en Runpod.
    texto = (RAIZ / "pruebas" / "datos" / "registro_video2mesh.txt").read_text(encoding="utf-8")
    datos, avisos, errores = trabajo.leer_registro(texto)
    assert avisos == [] and errores == []
    v = trabajo.veredicto({}, datos, avisos)
    e = v["elegido"]
    assert e["fotogramas_ubicados"] == "80 de 80" and e["camara"] == "SIMPLE_RADIAL"
    assert e["nitidez_mediana"] == 1004 and e["caras"] == 299999 and e["minutos"] == 28.4
    assert e["caras_antes_de_limpiar"] == 2476484 and e["piezas_sueltas_descartadas"] == 1202
    assert "_ubicados" not in e and "parametros_pedidos" not in e
    assert "80 de los 80" in v["porque"]
    # Con los valores por omisión no se quitó el plano: se ofrece como alternativa.
    assert [a["opcion"] for a in v["alternativas"]][0] == "Quitar la mesa o el piso"
    assert leer_veredicto({"veredicto": v}) == v  # el servidor lo acepta tal cual

    # Fotogramas sin ubicar y avisos pasan a los supuestos; lo ya pedido no se ofrece como alternativa.
    otro = texto.replace("80/80 fotogramas registrados", "57/80 fotogramas registrados")
    otro += "[09:15:29] AVISO: menos de la mitad de los fotogramas quedo registrada\n"
    datos, avisos, _ = trabajo.leer_registro(otro)
    v = trabajo.veredicto({"quitar_plano": True, "fin": 20, "calidad": "alta"}, datos, avisos)
    assert any("23 fotogramas sin ubicar" in s for s in v["supuestos"])
    assert any("Aviso del proceso" in s for s in v["supuestos"])
    assert v["alternativas"] == []
    assert trabajo.leer_registro("[09:00:00] ERROR: No se pudo abrir el video\n")[2] == ["No se pudo abrir el video"]

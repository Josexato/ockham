"""Un Runpod de mentira, para probar el camino completo sin gastar: recibe trabajos y los corre aquí mismo.

Habla lo que Ockham usa de Runpod (run, status, cancel) y ejecuta el trabajo «eco» con el mismo código que iría
dentro de un endpoint real.

    OCKHAM_POD_INSEGURO=1 python runpod_simulado.py 8089 <llave que se espera>

Además: GET /simulado/estado cuenta los envíos recibidos y guarda el último enlace de entrada, para que la prueba
compruebe que cada trabajo se envió una sola vez y que el enlace deja de servir cuando el trabajo termina.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plataformas" / "runpod"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plataformas" / "runpod" / "eco"))

import ockham_pod  # noqa: E402
from eco import eco  # noqa: E402

LLAVE = ""
TRABAJOS: dict[str, dict[str, Any]] = {}
ENVIOS: dict[str, int] = {}
ULTIMO_ENLACE = ""


def correr(id: str, evento: dict[str, Any]) -> None:
    trabajo = TRABAJOS[id]
    trabajo["status"] = "IN_PROGRESS"
    inicio = time.monotonic()
    try:
        salida = ockham_pod.atender(evento, eco)
        if trabajo["status"] == "CANCELLED":
            pass
        elif "error" in salida:  # así trata Runpod a un handler que devuelve «error»
            trabajo.update(status="FAILED", error=salida["error"])
        else:
            trabajo.update(status="COMPLETED", output=salida)
    except Exception as error:
        if trabajo["status"] != "CANCELLED":
            trabajo.update(status="FAILED", error=str(error))
    trabajo["executionTime"] = int((time.monotonic() - inicio) * 1000)


class Pedido(BaseHTTPRequestHandler):
    def responder(self, codigo: int, datos: dict[str, Any]) -> None:
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def autorizado(self) -> bool:
        if self.headers.get("Authorization") == f"Bearer {LLAVE}":
            return True
        self.responder(401, {"error": "llave incorrecta"})
        return False

    def do_GET(self) -> None:
        partes = self.path.strip("/").split("/")
        if self.path == "/simulado/estado":
            self.responder(200, {"envios": ENVIOS, "ultimo_enlace": ULTIMO_ENLACE})
        elif len(partes) == 4 and partes[0] == "v2" and partes[2] == "status" and self.autorizado():
            trabajo = TRABAJOS.get(partes[3])
            if trabajo is None:
                self.responder(404, {"error": "no existe"})
            else:
                self.responder(200, {"id": partes[3], **trabajo})

    def do_POST(self) -> None:
        global ULTIMO_ENLACE
        partes = self.path.strip("/").split("/")
        cuerpo = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if len(partes) < 3 or partes[0] != "v2" or not self.autorizado():
            return
        if partes[2] == "run":
            evento = json.loads(cuerpo)
            id = str(uuid.uuid4())
            TRABAJOS[id] = {"status": "IN_QUEUE"}
            pedido = evento["input"]
            ENVIOS[pedido["trabajo"]] = ENVIOS.get(pedido["trabajo"], 0) + 1
            ULTIMO_ENLACE = pedido["entradas"][0]["url"]
            threading.Thread(target=correr, args=(id, evento), daemon=True).start()
            self.responder(200, {"id": id, "status": "IN_QUEUE"})
        elif partes[2] == "cancel" and len(partes) == 4:
            if partes[3] in TRABAJOS and TRABAJOS[partes[3]]["status"] in ("IN_QUEUE", "IN_PROGRESS"):
                TRABAJOS[partes[3]]["status"] = "CANCELLED"
            self.responder(200, {"id": partes[3], "status": "CANCELLED"})

    def log_message(self, formato: str, *args: Any) -> None:
        pass


if __name__ == "__main__":
    LLAVE = sys.argv[2]
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), Pedido).serve_forever()  # noqa: S104

"""Lo que el servicio lee de su entorno. Nada de esto está escrito en el código ni en el repositorio."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Config:
    # Cómo conectarse a PostgreSQL con el usuario propio del servicio.
    base_de_datos: str
    # Llaves públicas con que Auth firma los JWT (JSON con la forma {"keys": [...]}).
    jwks: str
    # Quién emite los JWT que se aceptan: la dirección pública de Auth.
    emisor: str
    # Storage, por dentro de la red de Docker, y la llave de servicio para leer y escribir archivos.
    storage_url: str
    storage_llave: str
    # La llave pública que la app manda a Auth y a Storage en la cabecera «apikey». No es un secreto: identifica a la
    # app, no a un usuario, y sin sesión no da acceso a nada.
    llave_app: str
    carpeta_recetas: Path
    # La dirección por la que una máquina de afuera alcanza a este servidor: va en los enlaces de cada trabajo.
    url_publica: str = ""
    # Runpod: la llave vive sólo en el servidor. Sin llave, las recetas que usan Runpod no se ofrecen.
    runpod_llave: str = ""
    runpod_url: str = "https://api.runpod.ai"
    # Qué endpoint de Runpod ejecuta cada receta: {receta: identificador del endpoint}. Es un dato de cada
    # instalación, por eso no va en la receta. Una receta de Runpod sin endpoint no se ofrece.
    runpod_endpoints: dict[str, str] = field(default_factory=dict)
    # Cuántos trabajos pueden correr al mismo tiempo.
    a_la_vez: int = 4
    # Cada cuántos segundos el servicio mira si hay trabajos esperando.
    pausa_cola: float = 1.0

    @staticmethod
    def del_entorno() -> Config:
        def pedir(nombre: str) -> str:
            valor = os.environ.get(nombre, "")
            if not valor:
                raise RuntimeError(f"falta la variable de entorno {nombre}")
            return valor

        endpoints: dict[str, str] = {}
        for par in os.environ.get("OCKHAM_RUNPOD_ENDPOINTS", "").split(","):
            receta, _, endpoint = par.strip().partition("=")
            if receta and endpoint:
                endpoints[receta] = endpoint

        return Config(
            base_de_datos=pedir("OCKHAM_BASE_DE_DATOS"),
            jwks=pedir("OCKHAM_JWKS"),
            emisor=pedir("OCKHAM_EMISOR"),
            storage_url=os.environ.get("OCKHAM_STORAGE_URL", "http://storage:5000"),
            storage_llave=pedir("OCKHAM_STORAGE_LLAVE"),
            llave_app=pedir("OCKHAM_LLAVE_APP"),
            carpeta_recetas=Path(os.environ.get("OCKHAM_RECETAS", "/recetas")),
            url_publica=os.environ.get("OCKHAM_URL_PUBLICA", "").rstrip("/"),
            runpod_llave=os.environ.get("OCKHAM_RUNPOD_LLAVE", ""),
            runpod_url=os.environ.get("OCKHAM_RUNPOD_URL", "https://api.runpod.ai").rstrip("/"),
            runpod_endpoints=endpoints,
            a_la_vez=int(os.environ.get("OCKHAM_TRABAJOS_A_LA_VEZ", "4")),
            pausa_cola=float(os.environ.get("OCKHAM_PAUSA_COLA", "1.0")),
        )

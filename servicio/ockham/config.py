"""Lo que el servicio lee de su entorno. Nada de esto está escrito en el código ni en el repositorio."""

from __future__ import annotations

import os
from dataclasses import dataclass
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
    # Cada cuántos segundos el servicio mira si hay trabajos esperando.
    pausa_cola: float = 1.0

    @staticmethod
    def del_entorno() -> Config:
        def pedir(nombre: str) -> str:
            valor = os.environ.get(nombre, "")
            if not valor:
                raise RuntimeError(f"falta la variable de entorno {nombre}")
            return valor

        return Config(
            base_de_datos=pedir("OCKHAM_BASE_DE_DATOS"),
            jwks=pedir("OCKHAM_JWKS"),
            emisor=pedir("OCKHAM_EMISOR"),
            storage_url=os.environ.get("OCKHAM_STORAGE_URL", "http://storage:5000"),
            storage_llave=pedir("OCKHAM_STORAGE_LLAVE"),
            llave_app=pedir("OCKHAM_LLAVE_APP"),
            carpeta_recetas=Path(os.environ.get("OCKHAM_RECETAS", "/recetas")),
            pausa_cola=float(os.environ.get("OCKHAM_PAUSA_COLA", "1.0")),
        )

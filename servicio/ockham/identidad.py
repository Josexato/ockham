"""Quién llama: comprobación del JWT que emitió Auth.

Reglas (RFC 8725): se acepta un solo algoritmo, ES256; la llave se busca por su identificador entre las llaves
públicas de Auth; se exigen emisor, audiencia y vencimiento. Una llave simétrica que viniera en la lista se
ignora: aceptarla permitiría falsificar credenciales a quien la conociera.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from jwt import PyJWK

from .errores import Problema

ALGORITMO = "ES256"
AUDIENCIA = "authenticated"


@dataclass(frozen=True)
class Usuario:
    id: UUID
    correo: str
    sesion: str


class Verificador:
    def __init__(self, jwks: str, emisor: str) -> None:
        self.emisor = emisor
        self.llaves: dict[str, PyJWK] = {}
        for llave in json.loads(jwks).get("keys", []):
            if llave.get("kty") == "EC" and llave.get("crv") == "P-256" and llave.get("kid"):
                self.llaves[llave["kid"]] = PyJWK.from_dict(llave, algorithm=ALGORITMO)
        if not self.llaves:
            raise RuntimeError("no hay ninguna llave pública ES256 con que comprobar los JWT")

    def usuario(self, cabecera: str | None) -> Usuario:
        """El usuario de un pedido, a partir de su cabecera Authorization. Falla con 401 si no convence."""
        if not cabecera or not cabecera.lower().startswith("bearer "):
            raise Problema(401, "Falta el credencial", "El pedido tiene que traer Authorization: Bearer <JWT>.")
        ficha = cabecera[7:].strip()
        try:
            kid = jwt.get_unverified_header(ficha).get("kid", "")
            llave = self.llaves.get(kid)
            if llave is None:
                raise jwt.InvalidTokenError("llave desconocida")
            datos: dict[str, Any] = jwt.decode(
                ficha,
                llave.key,
                algorithms=[ALGORITMO],
                audience=AUDIENCIA,
                issuer=self.emisor,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
            if datos.get("role") != "authenticated" or datos.get("is_anonymous"):
                raise jwt.InvalidTokenError("no es un usuario con sesión")
            return Usuario(
                id=UUID(datos["sub"]),
                correo=str(datos.get("email", "")),
                sesion=str(datos.get("session_id", "")),
            )
        except jwt.ExpiredSignatureError as error:
            raise Problema(401, "El credencial venció", "Hay que renovar la sesión y repetir el pedido.") from error
        except (jwt.InvalidTokenError, ValueError, KeyError) as error:
            raise Problema(401, "El credencial no es válido") from error

"""La API del servicio Ockham. Todo cuelga de /ockham/v1."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from . import PROTOCOLO, VERSION
from .adaptadores import Adaptador, AdaptadorRemoto
from .adaptadores.local import Local
from .adaptadores.runpod import Runpod
from .archivos import DEPOSITO, Storage
from .config import Config
from .errores import Problema, responder_problema
from .identidad import Usuario, Verificador
from .perfiles import perfil, permitidas
from .recetas import Receta, cargar
from .trabajos import Trabajos, publico

PREFIJO = "/ockham/v1"


class PedidoDeTrabajo(BaseModel):
    receta: str = Field(description="Nombre de la receta, tal como la lista /recetas.")
    parametros: dict[str, Any] = Field(default_factory=dict, description="Parámetros, según el esquema de la receta.")
    entradas: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Archivos ya subidos a Storage: su ruta en el depósito «capturas» (empieza con tu identificador).",
    )


class Estado:
    """Lo que el servicio arma al arrancar y usan todos los pedidos."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.verificador = Verificador(config.jwks, config.emisor)
        self.recetas: dict[str, Receta] = cargar(config.carpeta_recetas)
        self.base = AsyncConnectionPool(config.base_de_datos, min_size=1, max_size=5, open=False)
        self.storage = Storage(config.storage_url, config.storage_llave)
        locales: dict[str, Adaptador] = {"local": Local()}
        remotos: dict[str, AdaptadorRemoto] = {}
        self.runpod: Runpod | None = None
        if config.runpod_llave and config.url_publica:
            self.runpod = Runpod(config.runpod_url, config.runpod_llave, config.runpod_endpoints)
            remotos["runpod-serverless"] = self.runpod

        # Una receta que este servidor no puede ejecutar no se ofrece (por ejemplo, las de Runpod cuando todavía no
        # se cargó la llave o no se dijo qué endpoint la ejecuta). No impide arrancar.
        def lista(receta: Receta) -> bool:
            if receta.adaptador == "runpod-serverless":
                return self.runpod is not None and receta.nombre in config.runpod_endpoints
            return receta.adaptador in locales

        for nombre in [n for n, r in self.recetas.items() if not lista(r)]:
            logging.getLogger("ockham").warning(
                "la receta %s no se ofrece: falta configurar su adaptador (%s)", nombre, self.recetas[nombre].adaptador
            )
            del self.recetas[nombre]
        self.trabajos = Trabajos(
            self.base, self.storage, self.recetas, locales, remotos, config.url_publica, config.a_la_vez
        )


def crear(config: Config | None = None) -> FastAPI:
    @asynccontextmanager
    async def vida(app: FastAPI) -> AsyncIterator[None]:
        estado = Estado(config or Config.del_entorno())
        await estado.base.open(wait=True, timeout=60)
        app.state.ockham = estado
        ciclo = asyncio.create_task(estado.trabajos.ciclo(estado.config.pausa_cola))
        try:
            yield
        finally:
            ciclo.cancel()
            with suppress(asyncio.CancelledError):
                await ciclo
            if estado.runpod is not None:
                await estado.runpod.cerrar()
            await estado.storage.cerrar()
            await estado.base.close()

    app = FastAPI(
        title="Ockham",
        version=VERSION,
        description="Protocolo entre la app Navaja y un servidor Ockham: perfil, recetas y trabajos.",
        lifespan=vida,
        openapi_url=f"{PREFIJO}/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.add_exception_handler(Problema, responder_problema)
    app.include_router(rutas())
    return app


def estado_de(request: Request) -> Estado:
    estado: Estado = request.app.state.ockham
    return estado


def usuario_de(request: Request, authorization: Annotated[str | None, Header()] = None) -> Usuario:
    return estado_de(request).verificador.usuario(authorization)


ConEstado = Annotated[Estado, Depends(estado_de)]
ConUsuario = Annotated[Usuario, Depends(usuario_de)]


def rutas() -> APIRouter:
    r = APIRouter(prefix=PREFIJO)

    @r.get(
        "/salud",
        summary="Si el servicio está vivo, qué protocolo habla y la llave pública de la app. No pide credencial.",
    )
    async def salud(estado: ConEstado) -> dict[str, Any]:
        # Con la dirección del servidor alcanza: de aquí la app saca la llave «apikey» para hablar con Auth y Storage.
        return {
            "servicio": "ockham",
            "version": VERSION,
            "protocolo": PROTOCOLO,
            "llave_app": estado.config.llave_app,
            "deposito": DEPOSITO,
        }

    @r.get("/perfil", summary="Quién eres para este servidor y qué puedes hacer.")
    async def ver_perfil(estado: ConEstado, usuario: ConUsuario) -> dict[str, Any]:
        fila = await perfil(estado.base, usuario.id)
        return {
            "usuario": str(usuario.id),
            "correo": usuario.correo,
            "rol": fila["rol"],
            "limites": {"trabajos_por_dia": fila["trabajos_dia"], "segundos_gpu_por_dia": fila["segundos_gpu_dia"]},
            "capacidades": [receta.nombre for receta in permitidas(fila, estado.recetas)],
        }

    @r.get("/recetas", summary="Las recetas que puedes usar, con el esquema de sus parámetros.")
    async def ver_recetas(estado: ConEstado, usuario: ConUsuario) -> dict[str, Any]:
        fila = await perfil(estado.base, usuario.id)
        return {"recetas": [receta.publica() for receta in permitidas(fila, estado.recetas)]}

    @r.put(
        "/trabajos/{id}",
        summary="Pide un trabajo. El identificador lo generas tú (un UUID): repetir el mismo pedido no crea otro.",
        status_code=202,
    )
    async def pedir(
        id: UUID, pedido: PedidoDeTrabajo, respuesta: Response, estado: ConEstado, usuario: ConUsuario
    ) -> dict[str, Any]:
        fila = await perfil(estado.base, usuario.id)
        receta = {r.nombre: r for r in permitidas(fila, estado.recetas)}.get(pedido.receta)
        if receta is None:
            raise Problema(403, "No tienes habilitada esa receta", f"Receta: {pedido.receta}.")
        trabajo, nuevo = await estado.trabajos.pedir(usuario.id, fila, id, receta, pedido.parametros, pedido.entradas)
        if not nuevo:
            respuesta.status_code = 200
        return publico(trabajo)

    @r.get("/trabajos/{id}", summary="El estado de un trabajo y, cuando termina, su resultado.")
    async def ver_trabajo(id: UUID, estado: ConEstado, usuario: ConUsuario) -> dict[str, Any]:
        trabajo = await estado.trabajos.ver(usuario.id, id)
        if trabajo is None:
            raise Problema(404, "No existe ese trabajo")
        return publico(trabajo)

    @r.get("/trabajos", summary="Tus trabajos, del más reciente al más viejo.")
    async def listar(
        estado: ConEstado, usuario: ConUsuario, cuantos: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> dict[str, Any]:
        return {"trabajos": [publico(t) for t in await estado.trabajos.listar(usuario.id, cuantos)]}

    @r.post("/trabajos/{id}/cancelar", summary="Cancela un trabajo que está en cola o corriendo en una plataforma.")
    async def cancelar(id: UUID, estado: ConEstado, usuario: ConUsuario) -> dict[str, Any]:
        return publico(await estado.trabajos.cancelar(usuario.id, id))

    # ------------------------------------------------------------------ enlaces de un trabajo
    # Los usa la máquina que procesa el trabajo, no la app. No llevan credencial de usuario: el secreto va en la
    # dirección, vale para un solo trabajo y deja de existir cuando el trabajo termina.

    @r.get("/enlaces/{secreto}/entrada/{indice}", summary="Enlace de un trabajo: baja una de sus entradas.")
    async def bajar_entrada(secreto: str, indice: int, estado: ConEstado) -> StreamingResponse:
        fila, _ = await estado.trabajos.por_enlace(secreto)
        return StreamingResponse(
            estado.trabajos.entrada_por_enlace(fila, indice), media_type="application/octet-stream"
        )

    @r.put("/enlaces/{secreto}/salida/{nombre}", summary="Enlace de un trabajo: entrega una de sus salidas.")
    async def subir_salida(secreto: str, nombre: str, request: Request, estado: ConEstado) -> dict[str, Any]:
        fila, receta = await estado.trabajos.por_enlace(secreto)
        return await estado.trabajos.salida_por_enlace(fila, receta, nombre, request.stream())

    return r


class SinSecretos(logging.Filter):
    """El secreto de un enlace va en la dirección: que no quede escrito en el registro de pedidos."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"/enlaces/[^/ ]+", "/enlaces/…", a) if isinstance(a, str) else a for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(SinSecretos())
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

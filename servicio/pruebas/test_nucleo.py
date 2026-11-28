"""Lo que se puede comprobar sin base de datos ni red: credenciales, recetas, archivos y huellas."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

from ockham.archivos import comprobar_entrada
from ockham.errores import Problema
from ockham.identidad import Verificador
from ockham.recetas import cargar, leer
from ockham.trabajos import huella
from ockham.veredicto import veredicto

EMISOR = "https://ockham.ejemplo.com/auth/v1"
RECETAS = Path(__file__).parent.parent / "recetas"


def par(kid: str) -> tuple[ec.EllipticCurvePrivateKey, dict[str, Any]]:
    privada = ec.generate_private_key(ec.SECP256R1())
    publica: dict[str, Any] = json.loads(ECAlgorithm.to_jwk(privada.public_key()))
    publica.update({"kid": kid, "alg": "ES256", "use": "sig"})
    return privada, publica


PRIVADA, PUBLICA = par("llave-1")
OTRA_PRIVADA, _ = par("llave-1")
SECRETO = "un-secreto-simetrico-de-mas-de-32-caracteres!!"
JWKS = json.dumps({"keys": [PUBLICA, {"kty": "oct", "kid": "vieja", "k": "c2VjcmV0bw"}]})


def ficha(llave: Any = PRIVADA, alg: str = "ES256", kid: str = "llave-1", **cambios: Any) -> str:
    ahora = int(time.time())
    datos: dict[str, Any] = {
        "sub": str(uuid4()),
        "iss": EMISOR,
        "aud": "authenticated",
        "role": "authenticated",
        "email": "alguien@example.com",
        "session_id": "s1",
        "iat": ahora,
        "exp": ahora + 900,
        "is_anonymous": False,
    }
    datos.update(cambios)
    datos = {k: v for k, v in datos.items() if v is not None}
    return jwt.encode(datos, llave, algorithm=alg, headers={"kid": kid})


def codigo(cabecera: str | None) -> int:
    with pytest.raises(Problema) as error:
        Verificador(JWKS, EMISOR).usuario(cabecera)
    return error.value.estado


def test_un_credencial_bueno_dice_quien_es() -> None:
    quien = uuid4()
    usuario = Verificador(JWKS, EMISOR).usuario("Bearer " + ficha(sub=str(quien)))
    assert usuario.id == quien
    assert usuario.correo == "alguien@example.com"


def test_sin_credencial_o_mal_formado() -> None:
    assert codigo(None) == 401
    assert codigo("Basic abc") == 401
    assert codigo("Bearer no-es-un-jwt") == 401


def test_vencido_o_para_otro_servidor() -> None:
    assert codigo("Bearer " + ficha(exp=int(time.time()) - 5)) == 401
    assert codigo("Bearer " + ficha(iss="https://otro.ejemplo.com/auth/v1")) == 401
    assert codigo("Bearer " + ficha(aud="otra-cosa")) == 401
    assert codigo("Bearer " + ficha(exp=None)) == 401


def test_firmado_por_otra_llave() -> None:
    assert codigo("Bearer " + ficha(llave=OTRA_PRIVADA)) == 401
    assert codigo("Bearer " + ficha(kid="desconocida")) == 401


def test_no_acepta_firma_simetrica_ni_sin_firma() -> None:
    # Confusión de algoritmos: un JWT firmado con un secreto no vale aunque nombre una llave conocida.
    assert codigo("Bearer " + ficha(llave=SECRETO, alg="HS256")) == 401
    assert codigo("Bearer " + ficha(llave=SECRETO, alg="HS256", kid="vieja")) == 401
    sin_firma = jwt.encode({"sub": str(uuid4()), "iss": EMISOR, "aud": "authenticated"}, None, algorithm="none")  # type: ignore[arg-type]
    assert codigo("Bearer " + sin_firma) == 401


def test_las_llaves_de_servicio_no_son_usuarios() -> None:
    assert codigo("Bearer " + ficha(role="service_role")) == 401
    assert codigo("Bearer " + ficha(role="anon")) == 401
    assert codigo("Bearer " + ficha(is_anonymous=True)) == 401


def test_sin_llaves_publicas_no_arranca() -> None:
    with pytest.raises(RuntimeError):
        Verificador(json.dumps({"keys": [{"kty": "oct", "kid": "x", "k": "c2VjcmV0bw"}]}), EMISOR)


def test_la_receta_de_prueba_se_lee_y_comprueba_parametros() -> None:
    recetas = cargar(RECETAS)
    eco = recetas["eco"]
    assert eco.adaptador == "local" and eco.salidas == ("informe.json",) and eco.para_todos
    assert "ejecucion" not in eco.publica()  # la configuración interna no sale del servidor
    eco.comprobar({"nota": "hola"}, ["a/b.zip"])
    for malos in ({"nota": 5}, {"otra": "x"}, {"nota": "x" * 201}):
        with pytest.raises(Problema) as error:
            eco.comprobar(malos, ["a/b.zip"])
        assert error.value.estado == 422
    with pytest.raises(Problema):
        eco.comprobar({}, [])
    with pytest.raises(Problema):
        eco.comprobar({}, ["a", "b"])


def test_una_receta_mal_escrita_no_se_carga(tmp_path: Path) -> None:
    base = json.loads((RECETAS / "eco.json").read_text(encoding="utf-8"))
    for cambio in ({"nombre": "Otro"}, {"salidas": ["../fuera.json"]}, {"parametros": {"type": "no-existe"}}):
        archivo = tmp_path / "eco.json"
        archivo.write_text(json.dumps({**base, **cambio}), encoding="utf-8")
        with pytest.raises(Exception):  # noqa: B017 - cualquier error impide arrancar
            leer(archivo)


def test_las_entradas_tienen_que_estar_en_la_carpeta_propia() -> None:
    yo = UUID("11111111-1111-1111-1111-111111111111")
    comprobar_entrada(yo, f"{yo}/captura.zip")
    comprobar_entrada(yo, f"{yo}/escaneos/torito 1.zip")
    for mala in (
        "22222222-2222-2222-2222-222222222222/captura.zip",
        f"{yo}/../22222222-2222-2222-2222-222222222222/x",
        f"/{yo}/x",
        f"{yo}//x",
        f"{yo}/x?download=1",
        "captura.zip",
        "",
    ):
        with pytest.raises(Problema):
            comprobar_entrada(yo, mala)


def test_la_huella_distingue_pedidos() -> None:
    a = huella("eco", {"nota": "x", "n": 1}, ["u/a.zip"])
    assert a == huella("eco", {"n": 1, "nota": "x"}, ["u/a.zip"])  # el orden de las claves no importa
    assert a != huella("eco", {"nota": "y", "n": 1}, ["u/a.zip"])
    assert a != huella("eco", {"nota": "x", "n": 1}, ["u/b.zip"])
    assert a != huella("otra", {"nota": "x", "n": 1}, ["u/a.zip"])


def test_el_veredicto_trae_las_cuatro_partes() -> None:
    v = veredicto({"mide_cm": 12.0}, "La hoja no se movió: 143 puntos coinciden.", ["La hoja estuvo quieta."])
    assert set(v) == {"elegido", "porque", "supuestos", "alternativas"}
    assert v["alternativas"] == []

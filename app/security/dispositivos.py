"""Dispositivos conocidos: navegadores que ya ingresaron a una cuenta.

El bloqueo por intentos fallidos protege la contraseña, pero deja afuera a su dueño si un
tercero falla a propósito con su email. Por eso cada ingreso correcto deja una cookie firmada:
el navegador que la tiene usa su propio contador y el bloqueo de la cuenta no lo alcanza.
Los demás navegadores comparten un único contador por cuenta, vengan de la IP que vengan.

La cookie no reemplaza a la contraseña ni abre una sesión. Si alguien la roba, solo consigue
los mismos pocos intentos que cualquier desconocido.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from flask import Response, current_app, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

DURACION = 180 * 24 * 3600  # segundos
RUTA = "/api/v1/auth/login"  # el navegador la envía solo al ingresar


def _firmador() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt="dispositivo-conocido")


def _huella(email: str) -> str:
    """Identifica la cuenta sin exponer el email en el navegador."""
    clave = current_app.secret_key.encode()
    return hmac.new(clave, f"dispositivo:{email}".encode(), hashlib.sha256).hexdigest()[:24]


def _cookie(huella: str) -> str:
    # Una por cuenta: en el mostrador, varias personas usan la misma computadora.
    return f"aemi_dispositivo_{huella}"


def identificar(email: str) -> str | None:
    """Identificador de este navegador si ya ingresó a esa cuenta; si no, None."""
    huella = _huella(email)
    try:
        cuenta, dispositivo = _firmador().loads(
            request.cookies.get(_cookie(huella), ""), max_age=DURACION
        )
    except (BadSignature, ValueError):
        return None
    return dispositivo if cuenta == huella else None


def recordar(respuesta: Response, email: str) -> None:
    huella = _huella(email)
    respuesta.set_cookie(
        _cookie(huella),
        _firmador().dumps([huella, identificar(email) or secrets.token_urlsafe(12)]),
        max_age=DURACION,
        path=RUTA,
        httponly=True,
        samesite="Strict",
        secure=current_app.config["SESSION_COOKIE_SECURE"],
    )

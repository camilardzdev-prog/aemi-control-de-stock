from __future__ import annotations

import os
import secrets

import pytest

PREFIJOS_ENTORNO = (
    "APP_",
    "DB_",
    "SECRET_KEY",
    "DEBUG",
    "SESSION_",
    "LOGIN_",
    "MAIL_",
    "RATELIMIT_",
    "TRUSTED_PROXY",
    "LOG_LEVEL",
    "MAX_UPLOAD",
    "STOCK_INSTANCE_PATH",
)

# URL sin servidor real: create_app no se conecta hasta que se usa la base.
DB_URL_INALCANZABLE = "mysql+pymysql://test_user@127.0.0.1:9/test_db"


@pytest.fixture
def entorno_limpio(monkeypatch, tmp_path):
    """Aísla cada test de la configuración real (instance/.env de desarrollo)."""
    for var in list(os.environ):
        if var.startswith(PREFIJOS_ENTORNO):
            monkeypatch.delenv(var, raising=False)
    instancia = tmp_path / "instance"
    instancia.mkdir()
    monkeypatch.setenv("STOCK_INSTANCE_PATH", str(instancia))
    return instancia


@pytest.fixture
def secret_fuerte():
    return secrets.token_urlsafe(48)


@pytest.fixture
def app(entorno_limpio, monkeypatch, secret_fuerte):
    from app import create_app

    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    return create_app({"SQLALCHEMY_DATABASE_URI": DB_URL_INALCANZABLE})


@pytest.fixture
def client(app):
    return app.test_client()


def simular_sesion(app, *, usuario_id: int = 1, rol: str = "admin", header: str | None = None):
    """Solo tests: marca el request como autenticado ANTES del control de acceso.

    Con ``header``, solo simula la sesión si el request trae ese header (su valor = id).
    """
    from flask import g, request

    def _simular():
        if header is None:
            g.usuario_id, g.usuario_rol = usuario_id, rol
        elif request.headers.get(header):
            g.usuario_id = int(request.headers[header])
            g.usuario_rol = request.headers.get("X-Prueba-Rol", rol)

    app.before_request_funcs.setdefault(None, []).insert(0, _simular)

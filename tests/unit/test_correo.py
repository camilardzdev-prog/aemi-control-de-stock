"""Configuración y armado de correos sin red ni base de datos."""

from __future__ import annotations

import pytest

from app.config import ConfigError, build_config
from app.errors import ValidacionError
from app.services import correo

URL = {"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"}


def test_fuera_de_produccion_el_modo_por_defecto_no_envia(entorno_limpio, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    cfg, _ = build_config(URL)
    assert cfg["MAIL_MODO"] == "archivo"


def test_en_produccion_por_defecto_esta_desactivado(entorno_limpio, monkeypatch, secret_fuerte):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    cfg, _ = build_config(URL)
    assert cfg["MAIL_MODO"] == "desactivado"


@pytest.mark.parametrize(
    ("variables", "mensaje"),
    [
        ({"MAIL_MODO": "enviar-todo"}, "MAIL_MODO"),
        ({"MAIL_MODO": "smtp"}, "MAIL_SMTP_HOST"),
        ({"MAIL_MODO": "smtp", "MAIL_SMTP_HOST": "smtp.example.com"}, "MAIL_REMITENTE"),
        ({"MAIL_SMTP_SEGURIDAD": "tls13"}, "MAIL_SMTP_SEGURIDAD"),
    ],
)
def test_configuracion_invalida(entorno_limpio, monkeypatch, variables, mensaje):
    monkeypatch.setenv("APP_ENV", "development")
    for k, v in variables.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ConfigError, match=mensaje):
        build_config(URL)


def test_estado_nunca_expone_la_contrasena(app):
    app.config.update(MAIL_SMTP_PASSWORD="clave-super-secreta", MAIL_SMTP_USUARIO="usuario")
    with app.app_context():
        estado = correo.estado()
    assert "clave-super-secreta" not in str(estado) and estado["usuario_configurado"] is True


def test_construccion_valida_y_sin_inyeccion_de_encabezados(app):
    app.config.update(MAIL_REMITENTE="avisos@negocio.example")
    with app.app_context():
        mensaje = correo.construir(correo.Mensaje(["a@example.com"], "Hola", "texto"))
        assert mensaje["To"] == "a@example.com" and mensaje["From"].endswith(
            "<avisos@negocio.example>"
        )
        with pytest.raises(ValidacionError):
            correo.construir(
                correo.Mensaje(["a@example.com"], "Hola\r\nBcc: espia@example.com", "x")
            )
        with pytest.raises(ValidacionError):
            correo.construir(correo.Mensaje(["no-email"], "Hola", "x"))
        with pytest.raises(ValidacionError):
            correo.construir(correo.Mensaje([], "Hola", "x"))

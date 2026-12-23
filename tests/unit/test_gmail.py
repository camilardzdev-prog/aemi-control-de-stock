"""Gmail y envío seguro: limpieza de la contraseña de aplicación, advertencias, bloqueo de
envíos reales fuera de producción y mensajes claros ante errores SMTP (sin red real)."""

from __future__ import annotations

import logging
import smtplib
import ssl

import pytest

from app.config import build_config, es_gmail, limpiar_password_google
from app.errors import AppError
from app.services import correo

URL = {"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"}
APP_PASSWORD = "abcdefghijklmnop"  # 16 letras: formato de contraseña de aplicación (ficticia)
GMAIL = {
    "MAIL_SMTP_HOST": "smtp.gmail.com",
    "MAIL_SMTP_PORT": "587",
    "MAIL_SMTP_SEGURIDAD": "starttls",
    "MAIL_SMTP_USUARIO": "avisos@example.com",
    "MAIL_REMITENTE": "avisos@example.com",
}


def _config(monkeypatch, entorno="development", **variables):
    monkeypatch.setenv("APP_ENV", entorno)
    for k, v in variables.items():
        monkeypatch.setenv(k, v)
    return build_config(URL)


@pytest.mark.parametrize(
    ("host", "usuario", "esperado"),
    [
        ("smtp.gmail.com", "", True),
        ("SMTP.GMAIL.COM", "x@negocio.example", True),  # Workspace con dominio propio
        ("smtp-relay.gmail.com", "", True),
        ("", "alguien@gmail.com", True),
        ("smtp.negocio.example", "alguien@gmail.com", False),
        ("smtp.office365.com", "x@negocio.example", False),
    ],
)
def test_deteccion_de_gmail(host, usuario, esperado):
    assert es_gmail(host, usuario) is esperado


def test_limpia_espacios_de_la_contrasena_de_aplicacion(entorno_limpio, monkeypatch):
    con_espacios = "abcd efgh ijkl  mnop "  # incluye espacio no separable (copiar y pegar)
    cfg, advertencias = _config(monkeypatch, **GMAIL, MAIL_SMTP_PASSWORD=con_espacios)
    assert cfg["MAIL_SMTP_PASSWORD"] == APP_PASSWORD
    assert [a for a in advertencias if "SECRET_KEY" not in a] == []  # configuración correcta
    assert limpiar_password_google(" ab cd\t") == "abcd"


def test_contrasena_con_espacios_desde_instance_env(entorno_limpio, monkeypatch):
    """Así queda si se pega tal cual la muestra Google en instance/.env."""
    from dotenv import dotenv_values

    archivo = entorno_limpio / ".env"
    archivo.write_text(
        "MAIL_SMTP_HOST=smtp.gmail.com\nMAIL_SMTP_PASSWORD=abcd efgh ijkl mnop\n",
        encoding="utf-8",
    )
    for clave, valor in dotenv_values(archivo).items():
        monkeypatch.setenv(clave, valor)  # monkeypatch las restaura al terminar
    monkeypatch.setenv("APP_ENV", "development")
    cfg, _ = build_config(URL)
    assert cfg["MAIL_SMTP_PASSWORD"] == APP_PASSWORD


def test_otros_proveedores_conservan_la_contrasena(entorno_limpio, monkeypatch):
    cfg, _ = _config(
        monkeypatch,
        MAIL_SMTP_HOST="smtp.negocio.example",
        MAIL_SMTP_USUARIO="avisos@negocio.example",
        MAIL_SMTP_PASSWORD="frase con espacios",
    )
    assert cfg["MAIL_SMTP_PASSWORD"] == "frase con espacios"


@pytest.mark.parametrize(
    ("variables", "fragmento"),
    [
        ({**GMAIL, "MAIL_REMITENTE": "ventas@example.com"}, "Enviar correo como"),
        ({**GMAIL, "MAIL_SMTP_PASSWORD": "MiClaveNormal2026!"}, "contraseña de aplicación"),
        ({**GMAIL, "MAIL_SMTP_USUARIO": ""}, "MAIL_SMTP_USUARIO"),
        ({**GMAIL, "MAIL_SMTP_PORT": "465"}, "Puerto 465"),
        ({**GMAIL, "MAIL_SMTP_SEGURIDAD": "ssl"}, "Puerto 587"),
        (
            {
                "MAIL_SMTP_HOST": "smtp.negocio.example",
                "MAIL_SMTP_USUARIO": "cuenta@proveedor.example",
                "MAIL_REMITENTE": "avisos@negocio.example",
            },
            "otro dominio",
        ),
    ],
)
def test_advertencias_de_configuracion(entorno_limpio, monkeypatch, variables, fragmento):
    variables = {"MAIL_SMTP_PASSWORD": APP_PASSWORD, **variables}
    _, advertencias = _config(monkeypatch, **variables)
    assert any(fragmento in a for a in advertencias), advertencias
    assert not any(variables["MAIL_SMTP_PASSWORD"] in a for a in advertencias if a)


def test_fuera_de_produccion_smtp_no_envia_sin_permiso_explicito(entorno_limpio, monkeypatch):
    cfg, advertencias = _config(
        monkeypatch, MAIL_MODO="smtp", MAIL_SMTP_PASSWORD=APP_PASSWORD, **GMAIL
    )
    assert cfg["MAIL_MODO"] == "archivo"
    assert any("MAIL_PERMITIR_ENVIO_REAL" in a for a in advertencias)

    cfg, _ = _config(monkeypatch, MAIL_PERMITIR_ENVIO_REAL="1")
    assert cfg["MAIL_MODO"] == "smtp"


def test_en_produccion_smtp_envia(entorno_limpio, monkeypatch, secret_fuerte):
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    cfg, _ = _config(
        monkeypatch, "production", MAIL_MODO="smtp", MAIL_SMTP_PASSWORD=APP_PASSWORD, **GMAIL
    )
    assert cfg["MAIL_MODO"] == "smtp"


class _SMTPFalso:
    """Reemplaza smtplib.SMTP: registra lo que pasa y puede fallar en el login."""

    conexiones: list = []
    error: BaseException | None = None

    def __init__(self, host, port, timeout=None):
        _SMTPFalso.conexiones.append((host, port))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, usuario, password):
        self.credenciales = (usuario, password)
        if _SMTPFalso.error:
            raise _SMTPFalso.error

    def send_message(self, mensaje, to_addrs=None):
        _SMTPFalso.enviados.append(mensaje)


@pytest.fixture
def smtp_falso(app, monkeypatch):
    _SMTPFalso.conexiones, _SMTPFalso.enviados, _SMTPFalso.error = [], [], None
    monkeypatch.setattr(smtplib, "SMTP", _SMTPFalso)
    app.config.update(
        MAIL_MODO="smtp",
        MAIL_SMTP_HOST="smtp.gmail.com",
        MAIL_SMTP_PORT=587,
        MAIL_SMTP_SEGURIDAD="starttls",
        MAIL_SMTP_USUARIO="avisos@example.com",
        MAIL_SMTP_PASSWORD=APP_PASSWORD,
        MAIL_REMITENTE="avisos@example.com",
    )
    return _SMTPFalso


def _mensaje():
    return correo.Mensaje(["destino@example.com"], "Prueba", "texto")


def test_bloqueo_final_sin_conectarse_fuera_de_produccion(app, smtp_falso):
    app.config["MAIL_PERMITIR_ENVIO_REAL"] = False
    with app.app_context(), pytest.raises(correo.EnvioRealBloqueadoError):
        correo.enviar(_mensaje())
    assert smtp_falso.conexiones == []  # ni siquiera intentó conectarse


def test_envio_permitido_explicitamente(app, smtp_falso):
    app.config["MAIL_PERMITIR_ENVIO_REAL"] = True
    with app.app_context():
        resultado = correo.enviar(_mensaje())
    assert resultado.enviado and smtp_falso.conexiones == [("smtp.gmail.com", 587)]
    assert len(smtp_falso.enviados) == 1


@pytest.mark.parametrize(
    ("error", "code", "fragmento"),
    [
        (
            smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted"),
            "credenciales_invalidas",
            "contraseña de aplicación",
        ),
        (
            smtplib.SMTPAuthenticationError(534, b"5.7.9 Application-specific password required"),
            "requiere_password_aplicacion",
            "verificación en 2 pasos",
        ),
        (
            smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"),
            "limite_envios",
            "límite",
        ),
        (
            smtplib.SMTPAuthenticationError(454, b"4.7.0 Too many login attempts"),
            "limite_envios",
            "límite",
        ),
        (ConnectionRefusedError(), "sin_conexion_smtp", "No se pudo conectar"),
        (ssl.SSLError("wrong version number"), "error_tls", "587 con starttls"),
        (
            smtplib.SMTPSenderRefused(553, b"5.7.1 Sender not allowed", "x@example.com"),
            "remitente_rechazado",
            "MAIL_REMITENTE",
        ),
    ],
)
def test_errores_smtp_con_mensaje_claro_y_sin_datos(
    app, smtp_falso, caplog, error, code, fragmento
):
    app.config["MAIL_PERMITIR_ENVIO_REAL"] = True
    smtp_falso.error = error
    with app.app_context(), caplog.at_level(logging.ERROR), pytest.raises(AppError) as exc:
        correo.enviar(_mensaje())
    assert exc.value.code == code and fragmento in exc.value.message
    assert exc.value.status == 503
    registro = caplog.text + exc.value.message
    assert APP_PASSWORD not in registro and "avisos@example.com" not in registro


def test_estado_informa_gmail_y_advertencias_sin_secretos(app):
    app.config.update(
        MAIL_SMTP_HOST="smtp.gmail.com",
        MAIL_SMTP_USUARIO="avisos@example.com",
        MAIL_SMTP_PASSWORD=APP_PASSWORD,
        MAIL_REMITENTE="otra@example.com",
    )
    with app.app_context():
        estado = correo.estado()
    assert estado["proveedor"] == "gmail" and estado["envio_real_permitido"] is False
    assert any("Enviar correo como" in a for a in estado["advertencias"])
    assert APP_PASSWORD not in str(estado)


def test_mensaje_de_prueba_sin_secretos(app):
    app.config.update(MAIL_SMTP_HOST="smtp.gmail.com", MAIL_SMTP_PASSWORD=APP_PASSWORD)
    with app.app_context():
        mensaje = correo.mensaje_prueba("a@example.com", negocio="Comercio", solicitado_por="Ana")
    assert mensaje.asunto == "[Comercio] Prueba de correo" and "Ana" in mensaje.texto
    assert APP_PASSWORD not in mensaje.texto

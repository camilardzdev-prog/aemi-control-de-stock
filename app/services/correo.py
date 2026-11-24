"""Envío de correos con modo seguro.

Modos (variable MAIL_MODO, por instalación):
- ``desactivado``: no envía nada; solo registra en el log que hubo un aviso.
- ``archivo``: guarda cada correo como .eml en ``instance/correos/`` y NUNCA lo envía
  (por defecto fuera de producción: imposible un envío real accidental en pruebas).
- ``smtp``: envía con el servidor configurado (STARTTLS o SSL). Las credenciales viven
  solo en el entorno (instance/.env), nunca en la base ni en el código.

Remitente y servidor son de cada negocio comprador; el producto no trae ninguno.
"""

from __future__ import annotations

import secrets
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from flask import current_app

from app.errors import AppError, ValidacionError
from app.validacion import normalizar_email


class CorreoNoDisponibleError(AppError):
    status = 503
    code = "correo_no_disponible"
    message = "No se pudo enviar el correo. Revisá la configuración de correo de la instalación."


@dataclass
class Mensaje:
    destinatarios: list[str]
    asunto: str
    texto: str
    html: str | None = None
    responder_a: str | None = None
    etiquetas: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ResultadoEnvio:
    modo: str
    enviado: bool
    destinatarios: int
    archivo: str | None = None


def estado() -> dict:
    """Estado de la configuración, sin secretos (para la pantalla de configuración)."""
    cfg = current_app.config
    return {
        "modo": cfg["MAIL_MODO"],
        "envia_correos_reales": cfg["MAIL_MODO"] == "smtp",
        "smtp_configurado": bool(cfg["MAIL_SMTP_HOST"] and cfg["MAIL_REMITENTE"]),
        "servidor": cfg["MAIL_SMTP_HOST"] or None,
        "puerto": cfg["MAIL_SMTP_PORT"],
        "seguridad": cfg["MAIL_SMTP_SEGURIDAD"],
        "remitente": cfg["MAIL_REMITENTE"] or None,
        "usuario_configurado": bool(cfg["MAIL_SMTP_USUARIO"]),
        # La contraseña nunca se devuelve ni se registra.
    }


def _validar(mensaje: Mensaje) -> list[str]:
    destinatarios = []
    for direccion in mensaje.destinatarios:
        normalizada = normalizar_email(direccion)
        if normalizada is None:
            raise ValidacionError(f"Dirección de correo inválida: {direccion!r}")
        destinatarios.append(normalizada)
    if not destinatarios:
        raise ValidacionError("No hay destinatarios configurados.", code="sin_destinatarios")
    if len(destinatarios) > 50:
        raise ValidacionError("Máximo 50 destinatarios por aviso.")
    if any(c in mensaje.asunto for c in "\r\n"):
        raise ValidacionError("Asunto inválido.")
    return sorted(set(destinatarios))


def construir(mensaje: Mensaje) -> EmailMessage:
    cfg = current_app.config
    destinatarios = _validar(mensaje)
    correo = EmailMessage()
    remitente = cfg["MAIL_REMITENTE"] or "no-configurado@invalid"
    correo["From"] = formataddr((cfg["MAIL_REMITENTE_NOMBRE"], remitente))
    # Con varios destinatarios se usa Bcc: ninguno ve las direcciones de los demás.
    if len(destinatarios) == 1:
        correo["To"] = destinatarios[0]
    else:
        correo["To"] = formataddr((cfg["MAIL_REMITENTE_NOMBRE"], remitente))
        correo["Bcc"] = ", ".join(destinatarios)
    correo["Subject"] = mensaje.asunto
    correo["Date"] = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S +0000")
    correo["Message-ID"] = make_msgid(domain=remitente.split("@")[-1])
    if mensaje.responder_a:
        correo["Reply-To"] = mensaje.responder_a
    correo.set_content(mensaje.texto)
    if mensaje.html:
        correo.add_alternative(mensaje.html, subtype="html")
    return correo


def _guardar_archivo(correo: EmailMessage) -> str:
    carpeta = Path(current_app.instance_path) / "correos"
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"{datetime.now(UTC):%Y%m%d_%H%M%S}_{secrets.token_hex(4)}.eml"
    (carpeta / nombre).write_bytes(bytes(correo))
    return nombre


def _enviar_smtp(correo: EmailMessage) -> None:
    cfg = current_app.config
    contexto = ssl.create_default_context()
    try:
        if cfg["MAIL_SMTP_SEGURIDAD"] == "ssl":
            servidor = smtplib.SMTP_SSL(
                cfg["MAIL_SMTP_HOST"],
                cfg["MAIL_SMTP_PORT"],
                timeout=cfg["MAIL_SMTP_TIMEOUT"],
                context=contexto,
            )
        else:
            servidor = smtplib.SMTP(
                cfg["MAIL_SMTP_HOST"], cfg["MAIL_SMTP_PORT"], timeout=cfg["MAIL_SMTP_TIMEOUT"]
            )
        with servidor:
            if cfg["MAIL_SMTP_SEGURIDAD"] == "starttls":
                servidor.starttls(context=contexto)
            if cfg["MAIL_SMTP_USUARIO"]:
                servidor.login(cfg["MAIL_SMTP_USUARIO"], cfg["MAIL_SMTP_PASSWORD"])
            servidor.send_message(correo)
    except (OSError, smtplib.SMTPException) as exc:
        # Solo el tipo de error: los mensajes de algunos servidores repiten el usuario.
        current_app.logger.error("Fallo de envío SMTP (%s)", exc.__class__.__name__)
        raise CorreoNoDisponibleError() from None


def enviar(mensaje: Mensaje) -> ResultadoEnvio:
    modo = current_app.config["MAIL_MODO"]
    correo = construir(mensaje)
    destinatarios = len(_validar(mensaje))
    if modo == "desactivado":
        current_app.logger.info("Correo no enviado (MAIL_MODO=desactivado): %s", mensaje.asunto)
        return ResultadoEnvio(modo, False, destinatarios)
    if modo == "archivo":
        archivo = _guardar_archivo(correo)
        current_app.logger.info("Correo guardado en instance/correos/%s (no enviado)", archivo)
        return ResultadoEnvio(modo, False, destinatarios, archivo)
    _enviar_smtp(correo)
    current_app.logger.info("Correo enviado por SMTP a %s destinatario(s)", destinatarios)
    return ResultadoEnvio(modo, True, destinatarios)

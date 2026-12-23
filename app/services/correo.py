"""Envío de correos con modo seguro.

Modos (variable MAIL_MODO, por instalación):
- ``desactivado``: no envía nada; solo registra en el log que hubo un aviso.
- ``archivo``: guarda cada correo como .eml en ``instance/correos/`` y NUNCA lo envía
  (por defecto fuera de producción: imposible un envío real accidental en pruebas).
- ``smtp``: envía con el servidor configurado (STARTTLS o SSL). Las credenciales viven
  solo en el entorno (instance/.env), nunca en la base ni en el código.

Remitente y servidor son de cada negocio comprador; el producto no trae ninguno.

Fuera de producción, ``smtp`` solo envía con ``MAIL_PERMITIR_ENVIO_REAL=1`` (si no, la
configuración lo pasa a ``archivo``). Además, ``_enviar_smtp`` vuelve a comprobarlo justo
antes de conectarse: un cambio de configuración en caliente tampoco puede enviar.

Un fallo es **confirmado** (nadie lo recibió: se puede reintentar) o **incierto** (se cortó
mientras se transmitía el mensaje o antes de la respuesta del servidor: puede haber
llegado). Ver ``CorreoNoDisponibleError.incierto`` y services/salida_correo.

Los errores del servidor se traducen a mensajes claros (contraseña de aplicación de Gmail
inválida, límite diario superado, conexión) sin repetir el texto del servidor, que a veces
incluye la cuenta.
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

from app.config import advertencias_correo, es_gmail
from app.errors import AppError, ValidacionError
from app.validacion import normalizar_email


class CorreoNoDisponibleError(AppError):
    status = 503
    code = "correo_no_disponible"
    message = "No se pudo enviar el correo. Revisá la configuración de correo de la instalación."

    # Ante la duda, incierto: reenviar algo que quizás llegó es peor que pedir que se verifique.
    def __init__(self, message: str | None = None, *, incierto: bool = True, **kwargs):
        super().__init__(message, **kwargs)
        self.incierto = incierto


MSJ_INCIERTO = (
    "Se cortó la comunicación con el servidor de correo antes de que confirmara la entrega. El "
    "mensaje puede haber llegado: verificalo con el destinatario o en la carpeta Enviados "
    "antes de volver a enviarlo."
)


class EnvioRealBloqueadoError(AppError):
    status = 409
    code = "envio_real_bloqueado"
    message = (
        "Esta copia no está en producción: el envío real está bloqueado. "
        "Usá MAIL_MODO=archivo o agregá MAIL_PERMITIR_ENVIO_REAL=1."
    )


# Diagnóstico: (code, mensaje). Los textos explican qué hacer, sin datos de la cuenta.
_GMAIL_CREDENCIALES = (
    "credenciales_invalidas",
    "Google rechazó el usuario o la contraseña de aplicación. Revisá que MAIL_SMTP_USUARIO "
    "sea la cuenta completa y generá una contraseña de aplicación nueva (Cuenta de Google → "
    "Seguridad → Contraseñas de aplicaciones; requiere la verificación en 2 pasos activa).",
)
_GMAIL_REQUIERE_APP = (
    "requiere_password_aplicacion",
    "Gmail no acepta la contraseña normal de la cuenta para enviar desde otros programas: "
    "generá una contraseña de aplicación (requiere la verificación en 2 pasos activa). En "
    "Google Workspace, el administrador del dominio puede tenerlas deshabilitadas.",
)
_LIMITE = (
    "limite_envios",
    "El proveedor de correo rechazó el envío por límite de envíos o por demasiados intentos. "
    "Esperá unas horas (los límites diarios de Google se reinician en 24 h) y reintentá.",
)
_CREDENCIALES = (
    "credenciales_invalidas",
    "El servidor rechazó el usuario o la contraseña (MAIL_SMTP_USUARIO / MAIL_SMTP_PASSWORD).",
)


def diagnosticar(exc: BaseException, *, gmail: bool) -> tuple[str, str]:
    """Traduce un error de smtplib o de red a (code, mensaje para el usuario)."""
    codigo = getattr(exc, "smtp_code", None)
    texto = getattr(exc, "smtp_error", b"")
    texto = (texto.decode("utf-8", "replace") if isinstance(texto, bytes) else str(texto)).lower()
    if (
        "5.4.5" in texto
        or "daily" in texto
        or "limit" in texto
        or "quota" in texto
        or ("4.7.0" in texto and ("too many" in texto or "temporar" in texto))
    ):
        return _LIMITE
    if isinstance(exc, smtplib.SMTPAuthenticationError) or codigo in (534, 535):
        if gmail and ("5.7.9" in texto or "application-specific" in texto):
            return _GMAIL_REQUIERE_APP
        return _GMAIL_CREDENCIALES if gmail else _CREDENCIALES
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return (
            "autenticacion_no_soportada",
            "El servidor no ofrece autenticación con esta seguridad: revisá MAIL_SMTP_SEGURIDAD "
            "(587 con starttls o 465 con ssl).",
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return ("destinatario_rechazado", "El servidor rechazó la dirección de destino.")
    if isinstance(exc, smtplib.SMTPDataError):
        return (
            "mensaje_rechazado",
            "El servidor de correo rechazó el mensaje: no se entregó a nadie.",
        )
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return (
            "remitente_rechazado",
            "El servidor rechazó el remitente (MAIL_REMITENTE): debe ser la cuenta autenticada "
            "o una dirección autorizada para enviar con ella.",
        )
    if isinstance(exc, ssl.SSLError):
        return (
            "error_tls",
            "Falló la conexión segura: revisá que MAIL_SMTP_SEGURIDAD coincida con el puerto "
            "(587 con starttls o 465 con ssl).",
        )
    if isinstance(exc, (OSError, smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return (
            "sin_conexion_smtp",
            "No se pudo conectar con el servidor de correo (MAIL_SMTP_HOST / MAIL_SMTP_PORT). "
            "Revisá los datos y que la red o el firewall permitan la salida a ese puerto.",
        )
    return ("error_smtp", CorreoNoDisponibleError.message)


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
    # enviado | parcial | archivado | desactivado | fallido | incierto
    estado: str = "enviado"
    rechazados: tuple[tuple[str, int], ...] = ()  # (dirección, código SMTP)
    error: AppError | None = field(default=None, compare=False)

    @classmethod
    def fallo(cls, mensaje: Mensaje, error: AppError) -> ResultadoEnvio:
        incierto = getattr(error, "incierto", False)
        return cls(
            current_app.config["MAIL_MODO"],
            False,
            len(set(mensaje.destinatarios)),
            estado="incierto" if incierto else "fallido",
            error=error,
        )

    @property
    def aceptados(self) -> int:
        return self.destinatarios - len(self.rechazados) if self.enviado else 0

    def detalle(self) -> dict:
        """Para la auditoría y la API."""
        datos = {
            "modo": self.modo,
            "estado": self.estado,
            "enviado": self.enviado,
            "destinatarios": self.destinatarios,
            "aceptados": self.aceptados,
            "rechazados": [{"email": e, "codigo": c} for e, c in self.rechazados],
        }
        if self.error is not None:
            datos["error"] = self.error.code
        return datos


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
        "proveedor": "gmail" if es_gmail(cfg["MAIL_SMTP_HOST"], cfg["MAIL_SMTP_USUARIO"]) else None,
        "envio_real_permitido": cfg["APP_ENV"] == "production" or cfg["MAIL_PERMITIR_ENVIO_REAL"],
        "advertencias": advertencias_correo(cfg),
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


def _vigilar_transmision(servidor) -> dict:
    """Marca cuándo empieza DATA: hasta ahí el servidor no tiene ningún mensaje que entregar."""
    fase = {"transmitiendo": False}
    data = getattr(servidor, "data", None)
    if data is not None:

        def vigilado(contenido):
            fase["transmitiendo"] = True
            return data(contenido)

        servidor.data = vigilado
    return fase


def _enviar_smtp(correo: EmailMessage, destinatarios: list[str]) -> dict[str, tuple[int, bytes]]:
    """Envía y devuelve los destinatarios que el servidor rechazó ({} si aceptó a todos)."""
    cfg = current_app.config
    if cfg["APP_ENV"] != "production" and not cfg.get("MAIL_PERMITIR_ENVIO_REAL"):
        raise EnvioRealBloqueadoError()
    contexto = ssl.create_default_context()
    fase = {"transmitiendo": False}
    rechazados = original = None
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
            try:
                if cfg["MAIL_SMTP_SEGURIDAD"] == "starttls":
                    servidor.starttls(context=contexto)
                if cfg["MAIL_SMTP_USUARIO"]:
                    servidor.login(cfg["MAIL_SMTP_USUARIO"], cfg["MAIL_SMTP_PASSWORD"])
                fase = _vigilar_transmision(servidor)
                # Destinatarios explícitos: con copia oculta, "To" es el propio remitente y
                # smtplib le mandaría también a él (y contaría su aceptación como entrega).
                rechazados = servidor.send_message(correo, to_addrs=destinatarios) or {}
            except (OSError, smtplib.SMTPException) as exc:
                original = exc  # la despedida (QUIT) puede fallar también y taparlo
                raise
    except (OSError, smtplib.SMTPException) as exc:
        if rechazados is not None:
            # El servidor ya había aceptado el mensaje: que falle el QUIT no lo deshace.
            current_app.logger.warning(
                "El servidor SMTP aceptó el correo pero falló el cierre (%s)",
                exc.__class__.__name__,
            )
            return rechazados
        exc = original or exc
        # Una respuesta de rechazo es una certeza; un corte después de DATA, no.
        respondio = isinstance(exc, smtplib.SMTPResponseException | smtplib.SMTPRecipientsRefused)
        if fase["transmitiendo"] and not respondio:
            current_app.logger.error(
                "Entrega SMTP incierta (%s): se cortó durante la transmisión",
                exc.__class__.__name__,
            )
            raise CorreoNoDisponibleError(
                MSJ_INCIERTO, code="entrega_incierta", incierto=True
            ) from None
        code, mensaje = diagnosticar(
            exc, gmail=es_gmail(cfg["MAIL_SMTP_HOST"], cfg["MAIL_SMTP_USUARIO"])
        )
        # Solo tipo, código SMTP y diagnóstico: el texto del servidor puede repetir el usuario.
        current_app.logger.error(
            "Fallo de envío SMTP (%s, código %s): %s",
            exc.__class__.__name__,
            getattr(exc, "smtp_code", "-"),
            code,
        )
        raise CorreoNoDisponibleError(mensaje, code=code, incierto=False) from None
    return rechazados


def enviar(mensaje: Mensaje) -> ResultadoEnvio:
    modo = current_app.config["MAIL_MODO"]
    correo = construir(mensaje)
    direcciones = _validar(mensaje)
    destinatarios = len(direcciones)
    if modo == "desactivado":
        current_app.logger.info("Correo no enviado (MAIL_MODO=desactivado): %s", mensaje.asunto)
        return ResultadoEnvio(modo, False, destinatarios, estado="desactivado")
    if modo == "archivo":
        try:
            archivo = _guardar_archivo(correo)
        except OSError:
            current_app.logger.exception("No se pudo guardar el correo en instance/correos")
            raise CorreoNoDisponibleError(
                "No se pudo guardar el correo en instance/correos. Revisá el espacio en disco y "
                "los permisos de la carpeta.",
                code="archivo_no_guardado",
                incierto=False,
            ) from None
        current_app.logger.info("Correo guardado en instance/correos/%s (no enviado)", archivo)
        return ResultadoEnvio(modo, False, destinatarios, archivo, estado="archivado")
    rechazados = tuple(
        sorted((d, codigo) for d, (codigo, _) in _enviar_smtp(correo, direcciones).items())
    )
    if rechazados:
        current_app.logger.warning(
            "Correo enviado por SMTP: %s de %s destinatario(s) rechazado(s), códigos %s",
            len(rechazados),
            destinatarios,
            sorted({codigo for _, codigo in rechazados}),
        )
    else:
        current_app.logger.info("Correo enviado por SMTP a %s destinatario(s)", destinatarios)
    return ResultadoEnvio(
        modo,
        True,
        destinatarios,
        estado="parcial" if rechazados else "enviado",
        rechazados=rechazados,
    )


def mensaje_prueba(destinatario: str, *, negocio: str, solicitado_por: str | None) -> Mensaje:
    """Correo corto para comprobar la configuración (sin datos del negocio ni secretos)."""
    cfg = current_app.config
    momento = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lineas = [
        f"Este es un correo de prueba de {negocio}.",
        "",
        "Si lo recibiste, el sistema de stock puede enviar avisos por correo.",
        f"Servidor: {cfg['MAIL_SMTP_HOST'] or '(no configurado)'}:{cfg['MAIL_SMTP_PORT']}",
        f"Generado: {momento}" + (f" por {solicitado_por}" if solicitado_por else ""),
        "",
        "Si no esperabas este correo, podés ignorarlo.",
    ]
    return Mensaje(
        destinatarios=[destinatario],
        asunto=f"[{negocio}] Prueba de correo",
        texto="\n".join(lineas),
    )

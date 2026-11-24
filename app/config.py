"""Configuración de aemicode-stock.

Regla: la configuración se lee EXCLUSIVAMENTE del entorno. El archivo opcional
``instance/.env`` se carga al entorno sin pisar variables ya definidas en el sistema.
No hay credenciales ni valores secretos en el código.
"""

from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ENTORNOS = frozenset({"production", "development", "testing"})

# Valores que nunca pueden usarse como SECRET_KEY real.
SECRETOS_INVALIDOS = frozenset(
    {"", "changeme", "change-me", "cambiar", "cambiame", "secret", "secreto", "dev", "test"}
)
LARGO_MINIMO_SECRET = 32

# Modo SQL estricto: MySQL rechaza datos inválidos en lugar de truncarlos en silencio.
SQL_MODE = (
    "STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,"
    "NO_ENGINE_SUBSTITUTION,ONLY_FULL_GROUP_BY"
)

# Rol lógico -> (variable de usuario, variable de contraseña)
DB_ROLES: dict[str, tuple[str, str]] = {
    "app": ("DB_APP_USER", "DB_APP_PASSWORD"),
    "migrator": ("DB_MIGRATOR_USER", "DB_MIGRATOR_PASSWORD"),
    "backup": ("DB_BACKUP_USER", "DB_BACKUP_PASSWORD"),
}

_VERDADEROS = {"1", "true", "yes", "si", "sí", "on"}
_FALSOS = {"0", "false", "no", "off"}


class ConfigError(RuntimeError):
    """Configuración inválida o insegura: la aplicación no debe arrancar."""


# ---------------------------------------------------------------- lectores
def _str(nombre: str, default: str = "") -> str:
    valor = os.environ.get(nombre)
    return default if valor is None else valor.strip()


def _requerido(nombre: str) -> str:
    valor = _str(nombre)
    if not valor:
        raise ConfigError(f"Falta la variable {nombre} (definila en instance/.env).")
    return valor


def _bool(nombre: str, default: bool) -> bool:
    valor = _str(nombre).lower()
    if not valor:
        return default
    if valor in _VERDADEROS:
        return True
    if valor in _FALSOS:
        return False
    raise ConfigError(f"{nombre} debe ser 1 o 0 (valor recibido no válido).")


def _int(nombre: str, default: int, *, minimo: int | None = None, maximo: int | None = None) -> int:
    valor = _str(nombre)
    if not valor:
        return default
    try:
        numero = int(valor)
    except ValueError as exc:
        raise ConfigError(f"{nombre} debe ser un número entero.") from exc
    if (minimo is not None and numero < minimo) or (maximo is not None and numero > maximo):
        raise ConfigError(f"{nombre} fuera de rango ({minimo}..{maximo}).")
    return numero


# ---------------------------------------------------------- instance / .env
def resolve_instance_path() -> Path:
    """Carpeta de datos de ESTA instalación (configuración, imágenes, respaldos, logs)."""
    crudo = os.environ.get("STOCK_INSTANCE_PATH", "").strip()
    return Path(crudo).resolve() if crudo else PROJECT_ROOT / "instance"


def load_env_file(instance_path: Path) -> bool:
    """Carga ``instance/.env`` sin sobrescribir variables ya presentes en el entorno."""
    from dotenv import load_dotenv

    archivo = instance_path / ".env"
    if archivo.is_file():
        load_dotenv(archivo, override=False, encoding="utf-8")
        return True
    return False


def read_version() -> str:
    try:
        return (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


# ------------------------------------------------------------------- base de datos
def build_db_url(rol: str = "app") -> URL:
    """URL de conexión para un rol (app / migrator / backup).

    ``URL.create`` escapa correctamente contraseñas con caracteres especiales;
    la contraseña nunca se concatena en un string.
    """
    if rol not in DB_ROLES:
        raise ConfigError(f"Rol de base de datos desconocido: {rol}")
    var_usuario, var_password = DB_ROLES[rol]
    usuario = _requerido(var_usuario)
    password = os.environ.get(var_password) or None
    return URL.create(
        "mysql+pymysql",
        username=usuario,
        password=password,
        host=_str("DB_HOST", "127.0.0.1"),
        port=_int("DB_PORT", 3306, minimo=1, maximo=65535),
        database=_requerido("DB_NAME"),
        query={"charset": "utf8mb4"},
    )


def engine_options() -> dict:
    return {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "isolation_level": "READ COMMITTED",
        "connect_args": {
            "connect_timeout": _int("DB_CONNECT_TIMEOUT", 5, minimo=1, maximo=60),
            # Todas las fechas se guardan en UTC; modo SQL estricto en cada conexión.
            "init_command": f"SET SESSION time_zone='+00:00', sql_mode='{SQL_MODE}'",
        },
    }


# ---------------------------------------------------------------- construcción
def build_config(overrides: dict | None = None) -> tuple[dict, list[str]]:
    """Arma y valida la configuración. Devuelve (config, advertencias).

    Lanza ``ConfigError`` si la configuración es inválida o insegura.
    """
    overrides = dict(overrides or {})
    advertencias: list[str] = []

    app_env = _str("APP_ENV", "production").lower()
    if app_env not in ENTORNOS:
        raise ConfigError(f"APP_ENV debe ser uno de: {', '.join(sorted(ENTORNOS))}.")
    produccion = app_env == "production"

    idle = _int("SESSION_IDLE_MINUTES", 30, minimo=5, maximo=24 * 60)
    max_upload_mb = _int("MAX_UPLOAD_MB", 5, minimo=1, maximo=50)

    cfg: dict = {
        "APP_ENV": app_env,
        "DEBUG": _bool("DEBUG", False),
        "TESTING": app_env == "testing",
        "SECRET_KEY": _str("SECRET_KEY"),
        "APP_TIMEZONE": _str("APP_TIMEZONE", "America/Argentina/Buenos_Aires"),
        "APP_VERSION": read_version(),
        # Sesión
        "SESSION_COOKIE_NAME": "aemicode_stock_sesion",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _bool("SESSION_COOKIE_SECURE", produccion),
        "PERMANENT_SESSION_LIFETIME": timedelta(minutes=idle),
        "SESSION_REFRESH_EACH_REQUEST": True,
        # No se usa "recordarme": la sesión siempre expira por inactividad.
        "REMEMBER_COOKIE_DURATION": timedelta(seconds=0),
        # CSRF: el token vive lo mismo que la sesión
        "WTF_CSRF_TIME_LIMIT": None,
        "WTF_CSRF_SSL_STRICT": produccion,
        # Límite de tamaño de request (subidas + margen para el formulario)
        "MAX_CONTENT_LENGTH": (max_upload_mb + 1) * 1024 * 1024,
        "MAX_UPLOAD_MB": max_upload_mb,
        # Rate limiting
        "SESSION_MAX_HORAS": _int("SESSION_MAX_HORAS", 12, minimo=1, maximo=72),
        "LOGIN_MAX_INTENTOS": _int("LOGIN_MAX_INTENTOS", 5, minimo=3, maximo=20),
        "LOGIN_BLOQUEO_MINUTOS": _int("LOGIN_BLOQUEO_MINUTOS", 15, minimo=1, maximo=24 * 60),
        "RATELIMIT_ENABLED": _bool("RATELIMIT_ENABLED", True),
        "RATELIMIT_STORAGE_URI": _str("RATELIMIT_STORAGE_URI", "memory://"),
        "RATELIMIT_HEADERS_ENABLED": True,
        "TRUSTED_PROXY_COUNT": _int("TRUSTED_PROXY_COUNT", 0, minimo=0, maximo=5),
        "LOG_LEVEL": _str("LOG_LEVEL", "INFO").upper(),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": engine_options(),
        # Correo: "desactivado" (no envía), "archivo" (guarda .eml en instance/correos,
        # nunca sale nada) o "smtp". Fuera de producción el valor por defecto es "archivo".
        "MAIL_MODO": _str("MAIL_MODO", "desactivado" if produccion else "archivo").lower(),
        "MAIL_SMTP_HOST": _str("MAIL_SMTP_HOST"),
        "MAIL_SMTP_PORT": _int("MAIL_SMTP_PORT", 587, minimo=1, maximo=65535),
        "MAIL_SMTP_SEGURIDAD": _str("MAIL_SMTP_SEGURIDAD", "starttls").lower(),
        "MAIL_SMTP_USUARIO": _str("MAIL_SMTP_USUARIO"),
        "MAIL_SMTP_PASSWORD": os.environ.get("MAIL_SMTP_PASSWORD") or "",
        "MAIL_SMTP_TIMEOUT": _int("MAIL_SMTP_TIMEOUT", 15, minimo=3, maximo=120),
        "MAIL_REMITENTE": _str("MAIL_REMITENTE"),
        "MAIL_REMITENTE_NOMBRE": _str("MAIL_REMITENTE_NOMBRE", "Sistema de stock"),
        # Fuera de producción, MAIL_MODO=smtp solo envía de verdad si esto está en 1:
        # evita que una copia de prueba o de desarrollo mande correos reales por error.
        "MAIL_PERMITIR_ENVIO_REAL": _bool("MAIL_PERMITIR_ENVIO_REAL", False),
    }
    cfg.update(overrides)

    if "SQLALCHEMY_DATABASE_URI" not in cfg:
        cfg["SQLALCHEMY_DATABASE_URI"] = build_db_url("app")

    advertencias.extend(_validar(cfg))
    return cfg, advertencias


# ---------------------------------------------------------------- correo
SERVIDORES_GOOGLE = ("smtp.gmail.com", "smtp.googlemail.com", "smtp-relay.gmail.com")
DOMINIOS_GMAIL = ("gmail.com", "googlemail.com")


def es_gmail(host: str, usuario: str = "") -> bool:
    """¿El SMTP es de Google (Gmail o Google Workspace)?"""
    host = (host or "").strip().lower()
    dominio = (usuario or "").rpartition("@")[2].strip().lower()
    return host in SERVIDORES_GOOGLE or (not host and dominio in DOMINIOS_GMAIL)


def limpiar_password_google(password: str) -> str:
    """Google muestra la contraseña de aplicación en grupos ("abcd efgh ijkl mnop"):
    se quitan todos los espacios (también los no separables que deja copiar y pegar).
    Las contraseñas de aplicación de Google no tienen espacios propios."""
    return "".join((password or "").split())


def advertencias_correo(cfg: dict) -> list[str]:
    """Problemas que no impiden arrancar pero suelen hacer fallar o rebotar los envíos.

    Nunca incluyen la contraseña ni partes de ella.
    """
    avisos: list[str] = []
    host, usuario = cfg["MAIL_SMTP_HOST"], cfg["MAIL_SMTP_USUARIO"]
    remitente = (cfg["MAIL_REMITENTE"] or "").lower()
    if not (host or usuario or remitente):
        return avisos
    puerto, seguridad = cfg["MAIL_SMTP_PORT"], cfg["MAIL_SMTP_SEGURIDAD"]
    if (puerto == 465 and seguridad != "ssl") or (puerto == 587 and seguridad == "ssl"):
        avisos.append(
            f"Puerto {puerto} con MAIL_SMTP_SEGURIDAD={seguridad}: lo habitual es 587 con "
            "starttls o 465 con ssl. Con otra combinación la conexión suele fallar."
        )
    if es_gmail(host, usuario):
        if not usuario or not cfg["MAIL_SMTP_PASSWORD"]:
            avisos.append(
                "Gmail exige MAIL_SMTP_USUARIO (la cuenta completa) y MAIL_SMTP_PASSWORD "
                "(una contraseña de aplicación)."
            )
        elif not (len(cfg["MAIL_SMTP_PASSWORD"]) == 16 and cfg["MAIL_SMTP_PASSWORD"].isalpha()):
            avisos.append(
                "MAIL_SMTP_PASSWORD no parece una contraseña de aplicación de Google (son 16 "
                "letras). La contraseña normal de la cuenta no sirve para SMTP."
            )
        if remitente and usuario and remitente != usuario.lower():
            avisos.append(
                "MAIL_REMITENTE no coincide con la cuenta de Gmail (MAIL_SMTP_USUARIO). Gmail "
                "reemplaza el remitente por la cuenta autenticada, salvo que esa dirección "
                "esté agregada y verificada en Gmail como 'Enviar correo como'."
            )
    elif remitente and "@" in usuario:
        dominio_usuario = usuario.rpartition("@")[2].lower()
        if remitente.rpartition("@")[2] != dominio_usuario:
            avisos.append(
                "MAIL_REMITENTE es de otro dominio que la cuenta SMTP: muchos servidores lo "
                "rechazan o los correos llegan como spam (SPF/DMARC)."
            )
    return avisos


def _validar_correo(cfg: dict) -> list[str]:
    if cfg["MAIL_MODO"] not in ("desactivado", "archivo", "smtp"):
        raise ConfigError("MAIL_MODO debe ser desactivado, archivo o smtp.")
    if cfg["MAIL_SMTP_SEGURIDAD"] not in ("starttls", "ssl", "ninguna"):
        raise ConfigError("MAIL_SMTP_SEGURIDAD debe ser starttls, ssl o ninguna.")
    if es_gmail(cfg["MAIL_SMTP_HOST"], cfg["MAIL_SMTP_USUARIO"]):
        cfg["MAIL_SMTP_PASSWORD"] = limpiar_password_google(cfg["MAIL_SMTP_PASSWORD"])
    advertencias: list[str] = []
    if cfg["MAIL_MODO"] == "smtp":
        faltantes = [v for v in ("MAIL_SMTP_HOST", "MAIL_REMITENTE") if not cfg[v]]
        if faltantes:
            raise ConfigError(f"Con MAIL_MODO=smtp faltan: {', '.join(faltantes)}.")
        if cfg["MAIL_SMTP_SEGURIDAD"] == "ninguna" and cfg["APP_ENV"] == "production":
            raise ConfigError("En producción el SMTP debe usar starttls o ssl.")
        if cfg["APP_ENV"] != "production" and not cfg["MAIL_PERMITIR_ENVIO_REAL"]:
            # Copia de prueba o desarrollo: nada sale del equipo salvo pedido explícito.
            cfg["MAIL_MODO"] = "archivo"
            advertencias.append(
                f"MAIL_MODO=smtp con APP_ENV={cfg['APP_ENV']}: los correos se guardan en "
                "instance/correos y NO se envían. Para enviar de verdad desde esta copia, "
                "agregá MAIL_PERMITIR_ENVIO_REAL=1."
            )
    advertencias.extend(advertencias_correo(cfg))
    return advertencias


def _validar(cfg: dict) -> list[str]:
    advertencias: list[str] = []
    produccion = cfg["APP_ENV"] == "production"
    advertencias.extend(_validar_correo(cfg))

    # Zona horaria
    try:
        ZoneInfo(cfg["APP_TIMEZONE"])
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"APP_TIMEZONE inválida: {cfg['APP_TIMEZONE']!r}.") from exc

    # Nivel de log
    if cfg["LOG_LEVEL"] not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ConfigError("LOG_LEVEL debe ser DEBUG, INFO, WARNING, ERROR o CRITICAL.")

    # SECRET_KEY
    secret = cfg.get("SECRET_KEY") or ""
    debil = (
        secret.lower() in SECRETOS_INVALIDOS
        or len(secret) < LARGO_MINIMO_SECRET
        or len(set(secret)) < 8
    )
    if debil:
        if produccion:
            raise ConfigError(
                "SECRET_KEY ausente o débil. Generá una con: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        cfg["SECRET_KEY"] = secrets.token_urlsafe(48)
        advertencias.append(
            "SECRET_KEY ausente o débil: se generó una clave temporal (las sesiones se "
            "pierden al reiniciar). Definí SECRET_KEY en instance/.env."
        )

    if produccion:
        if cfg["DEBUG"]:
            raise ConfigError("DEBUG=1 no está permitido con APP_ENV=production.")
        url = cfg["SQLALCHEMY_DATABASE_URI"]
        usuario = getattr(url, "username", None)
        if usuario is None and isinstance(url, str):
            from sqlalchemy.engine import make_url

            usuario = make_url(url).username
        if (usuario or "").lower() == "root":
            raise ConfigError(
                "La aplicación no puede conectarse a MySQL como 'root'. "
                "Usá el usuario de mínimo privilegio (DB_APP_USER)."
            )
        if not cfg["SESSION_COOKIE_SECURE"]:
            advertencias.append(
                "SESSION_COOKIE_SECURE=0 en producción: aceptable solo dentro de una red "
                "local de confianza. Si el sistema es accesible desde Internet, usá HTTPS."
            )
    return advertencias

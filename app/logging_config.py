"""Logging con request_id y redacción de secretos.

Los logs se escriben en ``instance/logs/`` (rotativos). Nunca deben contener
contraseñas, tokens ni cookies: el filtro ``RedactarSecretos`` los enmascara
como defensa adicional.
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, g, has_request_context

_PATRONES_SECRETOS = [
    # clave=valor / clave: valor  (password, secret, token, csrf, cookie, authorization)
    re.compile(
        r"(?i)\b(password|passwd|pwd|contrase(?:ñ|n)a|secret(?:_key)?|token|csrf_token|"
        r"cookie|authorization|api[_-]?key)\b(\s*[=:]\s*)([^\s,;&'\"]+)"
    ),
    # credenciales embebidas en URLs (usuario y clave antes de la arroba)
    re.compile(r"(://[^:/\s@]+:)([^@\s]+)(@)"),
]


class RedactarSecretos(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        mensaje = record.getMessage()
        redactado = _PATRONES_SECRETOS[0].sub(r"\1\2***", mensaje)
        redactado = _PATRONES_SECRETOS[1].sub(r"\1***\3", redactado)
        if redactado != mensaje:
            record.msg = redactado
            record.args = None
        return True


class AgregarRequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = getattr(g, "request_id", "-") if has_request_context() else "-"
        return True


FORMATO = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"


def configure_logging(app: Flask) -> None:
    nivel = getattr(logging, app.config.get("LOG_LEVEL", "INFO"), logging.INFO)
    formato = logging.Formatter(FORMATO)
    filtros = [AgregarRequestId(), RedactarSecretos()]

    app.logger.handlers.clear()
    app.logger.setLevel(nivel)
    app.logger.propagate = False

    handlers: list[logging.Handler] = []
    if app.config.get("APP_ENV") != "testing":
        logs_dir = Path(app.instance_path) / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                logs_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=10, encoding="utf-8"
            )
        )
    handlers.append(logging.StreamHandler())

    for handler in handlers:
        handler.setFormatter(formato)
        handler.setLevel(nivel)
        for filtro in filtros:
            handler.addFilter(filtro)
        app.logger.addHandler(handler)

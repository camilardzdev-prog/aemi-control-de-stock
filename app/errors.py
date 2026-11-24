"""Errores de dominio y respuestas de error uniformes.

Formato JSON de error para toda la API::

    {"error": {"code": "...", "message": "...", "details": {...}, "request_id": "..."}}

En ningún caso se devuelve la traza ni el mensaje interno de una excepción no
controlada: el detalle queda solo en el log del servidor, vinculado por ``request_id``.
"""

from __future__ import annotations

from typing import Any

from flask import Flask, g, jsonify, render_template, request
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException


class AppError(Exception):
    status = 400
    code = "solicitud_invalida"
    message = "La solicitud no es válida."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any = None,
        code: str | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message
        self.details = details
        if code:
            self.code = code
        if status:
            self.status = status


class ValidacionError(AppError):
    status = 422
    code = "validacion"
    message = "Hay datos inválidos."


class NoAutenticadoError(AppError):
    status = 401
    code = "no_autenticado"
    message = "Tenés que iniciar sesión."


class PermisoDenegadoError(AppError):
    status = 403
    code = "permiso_denegado"
    message = "No tenés permiso para realizar esta acción."


class NoEncontradoError(AppError):
    status = 404
    code = "no_encontrado"
    message = "El recurso no existe."


class ConflictoError(AppError):
    status = 409
    code = "conflicto"
    message = "La operación entra en conflicto con el estado actual."


class ServicioNoDisponibleError(AppError):
    status = 503
    code = "servicio_no_disponible"
    message = "El servicio no está disponible en este momento."


# Mensajes genéricos por código HTTP (no exponen detalles internos)
_MENSAJES_HTTP = {
    400: ("solicitud_invalida", "La solicitud no es válida."),
    401: ("no_autenticado", "Tenés que iniciar sesión."),
    403: ("permiso_denegado", "No tenés permiso para realizar esta acción."),
    404: ("no_encontrado", "El recurso no existe."),
    405: ("metodo_no_permitido", "Método no permitido."),
    413: ("archivo_demasiado_grande", "El archivo supera el tamaño máximo permitido."),
    429: ("demasiados_intentos", "Demasiados intentos. Esperá un momento y reintentá."),
    500: ("error_interno", "Ocurrió un error inesperado."),
}


def _quiere_json() -> bool:
    if request.path.startswith("/api/"):
        return True
    tipos = request.accept_mimetypes
    mejor = tipos.best_match(["application/json", "text/html"])
    return mejor == "application/json" and tipos[mejor] > tipos["text/html"]


def error_response(status: int, code: str, message: str, details: Any = None):
    request_id = getattr(g, "request_id", None)
    if _quiere_json():
        cuerpo: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
        if details is not None:
            cuerpo["details"] = details
        return jsonify({"error": cuerpo}), status
    html = render_template("error.html", status=status, message=message, request_id=request_id)
    return html, status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def _app_error(exc: AppError):
        if exc.status >= 500:
            app.logger.error("Error de servicio: %s", exc.code)
        return error_response(exc.status, exc.code, exc.message, exc.details)

    @app.errorhandler(CSRFError)
    def _csrf_error(exc: CSRFError):
        app.logger.warning("CSRF rechazado en %s %s", request.method, request.path)
        mensaje = "La sesión del formulario expiró o es inválida. Recargá la página."
        return error_response(400, "csrf_invalido", mensaje)

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        status = exc.code or 500
        code, mensaje = _MENSAJES_HTTP.get(status, ("error_http", exc.name))
        return error_response(status, code, mensaje)

    @app.errorhandler(Exception)
    def _error_no_controlado(exc: Exception):
        app.logger.exception("Error no controlado en %s %s", request.method, request.path)
        code, mensaje = _MENSAJES_HTTP[500]
        return error_response(500, code, mensaje)

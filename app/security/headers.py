"""Identificador de request y headers de seguridad aplicados a TODAS las respuestas."""

from __future__ import annotations

import secrets

from flask import Flask, Response, g, request

# CSP estricta: sin scripts ni estilos inline, sin recursos de terceros.
CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data: blob:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

HEADERS_FIJOS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    # Sistema privado: nada debe indexarse.
    "X-Robots-Tag": "noindex, nofollow, noarchive",
}


def register_request_id(app: Flask) -> None:
    @app.before_request
    def _asignar_request_id() -> None:
        g.request_id = secrets.token_hex(16)


def register_security_headers(app: Flask) -> None:
    produccion = app.config.get("APP_ENV") == "production"

    @app.after_request
    def _headers(resp: Response) -> Response:
        for nombre, valor in HEADERS_FIJOS.items():
            resp.headers.setdefault(nombre, valor)
        request_id = getattr(g, "request_id", None)
        if request_id:
            resp.headers["X-Request-ID"] = request_id
        # Datos de negocio: nunca en cachés (salvo que la vista fije una política privada,
        # como las imágenes de productos: "private", solo en el navegador del usuario).
        es_dato = request.path.startswith("/api/") or resp.mimetype == "text/html"
        if es_dato and "private" not in resp.headers.get("Cache-Control", ""):
            resp.headers["Cache-Control"] = "no-store"
        if produccion and request.is_secure:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

"""Sesión: login, logout, datos de la sesión y cambio de contraseña propia."""

from __future__ import annotations

from flask import current_app, g, jsonify, request
from flask_login import current_user
from flask_wtf.csrf import generate_csrf

from app.api.respuestas import ok
from app.api.v1 import bp
from app.extensions import limiter
from app.schemas import cargar
from app.schemas.usuarios import CambiarPasswordEsquema, LoginEsquema
from app.security.auth import finalizar_sesion, iniciar_sesion
from app.services import usuarios
from app.validacion import normalizar_email


def _clave_por_email() -> str:
    datos = request.get_json(silent=True) or {}
    email = normalizar_email(str(datos.get("email", ""))) or "invalido"
    return f"login:{email}"


def _solo_fallos(respuesta) -> bool:
    return respuesta.status_code in (401, 429)


@bp.post("/auth/login")
@limiter.limit("30 per minute", deduct_when=_solo_fallos)  # por IP
@limiter.limit(
    lambda: f"{current_app.config['LOGIN_MAX_INTENTOS']} per 15 minutes",
    key_func=_clave_por_email,
    deduct_when=_solo_fallos,
)  # por email, exista o no (respuesta uniforme)
def auth_login():
    datos = cargar(LoginEsquema(), request.get_json(silent=True))
    usuario = usuarios.autenticar(datos["email"], datos["password"])
    iniciar_sesion(usuario)
    g.usuario_id, g.usuario_rol = usuario.id, usuario.rol
    # La sesión se regeneró: el token CSRF anterior ya no sirve.
    return jsonify({"data": usuarios.serializar_sesion(usuario), "csrf_token": generate_csrf()})


@bp.post("/auth/logout")
def auth_logout():
    usuarios.cerrar_sesiones(current_user.id)
    finalizar_sesion()
    return ok({"sesion": "cerrada"})


@bp.get("/auth/sesion")
def auth_sesion():
    return ok(usuarios.serializar_sesion(current_user))


@bp.post("/auth/cambiar-password")
@limiter.limit("10 per 15 minutes", key_func=lambda: f"password:{current_user.get_id()}")
def auth_cambiar_password():
    datos = cargar(CambiarPasswordEsquema(), request.get_json(silent=True))
    usuario = usuarios.cambiar_password_propia(current_user.id, datos["actual"], datos["nueva"])
    # Se cierran las demás sesiones; este dispositivo continúa con una sesión nueva.
    iniciar_sesion(usuario)
    return jsonify({"data": {"password": "actualizada"}, "csrf_token": generate_csrf()})

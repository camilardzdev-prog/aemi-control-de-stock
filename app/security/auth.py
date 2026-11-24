"""Autenticación por sesión (Flask-Login) y política de acceso por defecto.

- La cookie de sesión guarda "id:version_sesion". Si el usuario cambia/restablece su
  contraseña, cambia de rol, se desactiva o cierra sesión, ``version_sesion`` aumenta y
  TODAS las sesiones anteriores (incluidas copias robadas de la cookie) dejan de valer.
- Expiración por inactividad (SESSION_IDLE_MINUTES) y por duración máxima absoluta
  (SESSION_MAX_HORAS), aunque haya actividad.
- Acceso denegado por defecto: toda ruta de /api exige sesión salvo una lista blanca;
  toda página exige sesión salvo el login.
"""

from __future__ import annotations

import time

from flask import Flask, g, redirect, request, session, url_for
from flask_login import current_user, login_user, logout_user

from app.errors import NoAutenticadoError
from app.extensions import db, login_manager

# Endpoints accesibles sin sesión.
API_PUBLICOS = frozenset({"api_v1.health", "api_v1.auth_login"})
PAGINAS_PUBLICAS = frozenset({"pages.login", "pages.robots", "static", "estatico_versionado"})


def _es_api() -> bool:
    return request.path.startswith("/api/")


def iniciar_sesion(usuario) -> None:
    session.clear()  # evita fijación de sesión: nada del estado anónimo sobrevive
    login_user(usuario, remember=False, fresh=True)
    session.permanent = True
    session["inicio"] = int(time.time())


def finalizar_sesion() -> None:
    logout_user()
    session.clear()


def init_auth(app: Flask) -> None:
    login_manager.init_app(app)
    login_manager.session_protection = "basic"
    max_segundos = app.config["SESSION_MAX_HORAS"] * 3600

    @login_manager.user_loader
    def _cargar_usuario(identificador: str):
        from app.models import Usuario

        try:
            usuario_id, version = (int(p) for p in identificador.split(":"))
        except ValueError:
            return None
        usuario = db.session.get(Usuario, usuario_id)
        if usuario is None or not usuario.activo or usuario.version_sesion != version:
            return None
        return usuario

    @login_manager.unauthorized_handler
    def _no_autorizado():
        if _es_api():
            raise NoAutenticadoError()
        return redirect(url_for("pages.login", siguiente=request.path))

    @app.before_request
    def _contexto_y_acceso():
        session.permanent = True
        if current_user.is_authenticated:
            inicio = session.get("inicio", 0)
            if time.time() - inicio > max_segundos:
                finalizar_sesion()
            else:
                g.usuario_id = current_user.id
                g.usuario_rol = current_user.rol

        endpoint = request.endpoint
        if endpoint is None:
            return None  # ruta inexistente: 404 normal
        if g.get("usuario_id") is not None:
            return None
        if _es_api():
            if endpoint not in API_PUBLICOS:
                raise NoAutenticadoError()
        elif endpoint not in PAGINAS_PUBLICAS:
            return redirect(url_for("pages.login", siguiente=request.path))
        return None

"""Contexto del usuario autenticado en el request actual.

En la Etapa 4 la autenticación (Flask-Login) completa ``g.usuario_id`` en cada request.
Los servicios usan estas funciones en lugar de depender de Flask-Login directamente.
"""

from __future__ import annotations

from flask import g, has_request_context

from app.errors import NoAutenticadoError


def usuario_actual_id(*, obligatorio: bool = True) -> int | None:
    usuario_id = g.get("usuario_id") if has_request_context() else None
    if usuario_id is None and obligatorio:
        raise NoAutenticadoError()
    return usuario_id

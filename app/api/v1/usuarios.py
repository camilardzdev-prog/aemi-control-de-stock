"""Administración de usuarios (solo con el permiso usuarios.administrar)."""

from __future__ import annotations

from flask import request
from sqlalchemy import or_, select

from app.api.decoradores import idempotente
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Usuario
from app.schemas import cargar
from app.schemas.usuarios import (
    RestablecerPasswordEsquema,
    UsuarioActualizarEsquema,
    UsuarioCrearEsquema,
)
from app.security.contexto import usuario_actual_id
from app.security.permisos import ROLES, requiere_permiso
from app.services import usuarios

ORDEN = {
    "nombre": Usuario.nombre,
    "email": Usuario.email,
    "rol": Usuario.rol,
    "creado_en": Usuario.creado_en,
    "ultimo_login": Usuario.ultimo_login,
}


@bp.get("/usuarios")
@requiere_permiso("usuarios.administrar")
def usuarios_listar():
    consulta = select(Usuario)
    texto = (request.args.get("q") or "").strip()
    if texto:
        if len(texto) > 100:
            raise ValidacionError(details={"campos": {"q": "Máximo 100 caracteres."}})
        patron = f"%{texto}%"
        consulta = consulta.where(or_(Usuario.nombre.like(patron), Usuario.email.like(patron)))
    rol = request.args.get("rol")
    if rol:
        if rol not in ROLES:
            raise ValidacionError(details={"campos": {"rol": f"Valores: {', '.join(ROLES)}"}})
        consulta = consulta.where(Usuario.rol == rol)
    activo = request.args.get("activo")
    if activo in ("1", "0"):
        consulta = consulta.where(Usuario.activo.is_(activo == "1"))
    consulta = consulta.order_by(*parametro_orden(ORDEN, "nombre"), Usuario.id)
    return paginado(db.session, consulta, parametros_paginacion(), usuarios.serializar)


@bp.get("/usuarios/<int:usuario_id>")
@requiere_permiso("usuarios.administrar")
def usuarios_detalle(usuario_id: int):
    usuario = db.session.get(Usuario, usuario_id)
    if usuario is None:
        raise NoEncontradoError("El usuario no existe.")
    return ok(usuarios.serializar(usuario))


@bp.post("/usuarios")
@requiere_permiso("usuarios.administrar")
@idempotente("usuarios.crear", excluir_del_hash=("password",))
def usuarios_crear(payload, session):
    datos = cargar(UsuarioCrearEsquema(), payload)
    usuario = usuarios.crear(session, datos, actor_id=usuario_actual_id())
    return 201, usuarios.serializar(usuario)


@bp.patch("/usuarios/<int:usuario_id>")
@requiere_permiso("usuarios.administrar")
@idempotente("usuarios.actualizar")
def usuarios_actualizar(payload, session, usuario_id: int):
    cambios = cargar(UsuarioActualizarEsquema(), payload)
    usuario = usuarios.actualizar(session, usuario_id, cambios, actor_id=usuario_actual_id())
    return 200, usuarios.serializar(usuario)


@bp.post("/usuarios/<int:usuario_id>/password")
@requiere_permiso("usuarios.administrar")
@idempotente("usuarios.restablecer_password", excluir_del_hash=("password",))
def usuarios_restablecer_password(payload, session, usuario_id: int):
    datos = cargar(RestablecerPasswordEsquema(), payload)
    usuarios.restablecer_password(
        session, usuario_id, datos["password"], actor_id=usuario_actual_id()
    )
    return 200, {"id": usuario_id, "password": "restablecida", "sesiones": "cerradas"}

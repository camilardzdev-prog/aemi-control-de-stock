"""Categorías: consulta (productos.ver) y edición (categorias.editar)."""

from __future__ import annotations

from flask import request

from app.api.decoradores import idempotente
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Categoria
from app.schemas import cargar
from app.schemas.catalogo import CategoriaActualizarEsquema, CategoriaNuevaEsquema
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import catalogo


@bp.get("/categorias")
@requiere_permiso("productos.ver")
def categorias_listar():
    consulta = catalogo.consulta_categorias()
    texto = (request.args.get("q") or "").strip()
    if len(texto) > 80:
        raise ValidacionError(details={"campos": {"q": "Máximo 80 caracteres."}})
    if texto:
        consulta = consulta.where(Categoria.nombre.like(catalogo.patron_like(texto), escape="\\"))
    activo = request.args.get("activo", "1")
    if activo in ("0", "1"):
        consulta = consulta.where(Categoria.activo.is_(activo == "1"))
    consulta = consulta.order_by(
        *parametro_orden({"nombre": Categoria.nombre}, "nombre"), Categoria.id
    )
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda fila: catalogo.serializar_categoria(fila[0], fila[1]),
        escalares=False,
    )


@bp.get("/categorias/<int:categoria_id>")
@requiere_permiso("productos.ver")
def categorias_detalle(categoria_id: int):
    fila = db.session.execute(
        catalogo.consulta_categorias().where(Categoria.id == categoria_id)
    ).first()
    if fila is None:
        raise NoEncontradoError("La categoría no existe.")
    return ok(catalogo.serializar_categoria(fila[0], fila[1]))


@bp.post("/categorias")
@requiere_permiso("categorias.editar")
@idempotente("categorias.crear")
def categorias_crear(payload, session):
    datos = cargar(CategoriaNuevaEsquema(), payload)
    categoria = catalogo.crear_categoria(session, datos, actor_id=usuario_actual_id())
    return 201, catalogo.serializar_categoria(categoria, 0)


@bp.patch("/categorias/<int:categoria_id>")
@requiere_permiso("categorias.editar")
@idempotente("categorias.actualizar")
def categorias_actualizar(payload, session, categoria_id: int):
    cambios = cargar(CategoriaActualizarEsquema(), payload)
    categoria = catalogo.actualizar_categoria(
        session, categoria_id, cambios, actor_id=usuario_actual_id()
    )
    return 200, catalogo.serializar_categoria(categoria)

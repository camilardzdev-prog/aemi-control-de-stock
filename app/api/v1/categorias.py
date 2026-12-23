"""Categorías: consulta (productos.ver) y edición (categorias.editar)."""

from __future__ import annotations

from flask import request

from app.api.decoradores import idempotente
from app.api.parametros import activo_pedido
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.schemas import cargar
from app.schemas.catalogo import CategoriaActualizarEsquema, CategoriaNuevaEsquema
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import catalogo


@bp.get("/categorias")
@requiere_permiso("productos.ver")
def categorias_listar():
    texto = (request.args.get("q") or "").strip()
    if len(texto) > 80:
        raise ValidacionError(details={"campos": {"q": "Máximo 80 caracteres."}})
    consulta = catalogo.categorias(
        texto, activo_pedido(), orden=parametro_orden(catalogo.ORDEN_CATEGORIAS, "nombre")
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
    fila = catalogo.categoria_por_id(db.session, categoria_id)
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

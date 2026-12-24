"""Productos, variantes e imágenes. Los costos se incluyen solo con ``productos.ver_costos``."""

from __future__ import annotations

import re

from flask import request

from app.api.decoradores import idempotente
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Producto, Variante
from app.schemas import cargar
from app.schemas.catalogo import (
    ProductoActualizarEsquema,
    ProductoNuevoEsquema,
    VarianteActualizarEsquema,
    VarianteNuevaEsquema,
)
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import busqueda, catalogo, imagenes
from app.services.transacciones import ejecutar_transaccion

ESTADOS = ("agotado", "bajo")


def _ver_costos() -> bool:
    return puede("productos.ver_costos")


def _entero_opcional(nombre: str) -> int | None:
    valor = request.args.get(nombre)
    if valor in (None, ""):
        return None
    try:
        return int(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Debe ser un número entero."}}) from None


@bp.get("/productos")
@requiere_permiso("productos.ver")
def productos_listar():
    texto = (request.args.get("q") or "").strip()
    if len(texto) > 100:
        raise ValidacionError(details={"campos": {"q": "Máximo 100 caracteres."}})
    estado = request.args.get("estado") or None
    if estado is not None and estado not in ESTADOS:
        raise ValidacionError(details={"campos": {"estado": f"Valores: {', '.join(ESTADOS)}"}})
    activo = request.args.get("activo", "1")
    if activo not in ("0", "1", "todos"):
        raise ValidacionError(details={"campos": {"activo": "Valores: 1, 0, todos"}})

    consulta, agregados = catalogo.consulta_productos(
        texto=texto, categoria_id=_entero_opcional("categoria_id"), activo=activo, estado=estado
    )
    orden = {
        "nombre": Producto.nombre,
        "creado_en": Producto.creado_en,
        "stock": agregados.c.stock_total,
    }
    consulta = consulta.order_by(*parametro_orden(orden, "nombre"), Producto.id)
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        catalogo.serializar_fila_listado,
        escalares=False,
    )


def _producto(producto_id: int) -> Producto:
    producto = db.session.get(Producto, producto_id)
    if producto is None:
        raise NoEncontradoError("El producto no existe.")
    return producto


@bp.get("/productos/<int:producto_id>")
@requiere_permiso("productos.ver")
def productos_detalle(producto_id: int):
    producto = _producto(producto_id)
    return ok(catalogo.serializar_producto(db.session, producto, ver_costos=_ver_costos()))


@bp.post("/productos")
@requiere_permiso("productos.editar")
@idempotente("productos.crear")
def productos_crear(payload, session):
    datos = cargar(ProductoNuevoEsquema(), payload)
    producto = catalogo.crear_producto(session, datos, actor_id=usuario_actual_id())
    return 201, catalogo.serializar_producto(session, producto, ver_costos=True)


@bp.patch("/productos/<int:producto_id>")
@requiere_permiso("productos.editar")
@idempotente("productos.actualizar")
def productos_actualizar(payload, session, producto_id: int):
    cambios = cargar(ProductoActualizarEsquema(), payload)
    producto = catalogo.actualizar_producto(
        session, producto_id, cambios, actor_id=usuario_actual_id()
    )
    return 200, catalogo.serializar_producto(session, producto, ver_costos=True)


@bp.post("/productos/<int:producto_id>/variantes")
@requiere_permiso("productos.editar")
@idempotente("variantes.crear")
def variantes_crear(payload, session, producto_id: int):
    datos = cargar(VarianteNuevaEsquema(), payload)
    variante = catalogo.agregar_variante(session, producto_id, datos, actor_id=usuario_actual_id())
    return 201, catalogo.serializar_variante(variante, ver_costos=True)


@bp.patch("/variantes/<int:variante_id>")
@requiere_permiso("productos.editar")
@idempotente("variantes.actualizar")
def variantes_actualizar(payload, session, variante_id: int):
    cambios = cargar(VarianteActualizarEsquema(), payload)
    variante = catalogo.actualizar_variante(
        session, variante_id, cambios, actor_id=usuario_actual_id()
    )
    return 200, catalogo.serializar_variante(variante, ver_costos=True)


@bp.get("/variantes")
@requiere_permiso("productos.ver")
def variantes_buscar():
    """Buscador de ventas y movimientos: variantes con el nombre de su producto, en una
    sola consulta (código de barras exacto, SKU por prefijo o palabras del nombre).

    Con ``ids`` (separados por coma) devuelve esas, para retomar una carga a medio hacer."""
    if "ids" in request.args:
        pedidos = request.args["ids"].split(",")
        if len(pedidos) > busqueda.LIMITE_MAXIMO or not all(
            re.fullmatch(r"[1-9][0-9]{0,18}", i) for i in pedidos
        ):
            error = f"Hasta {busqueda.LIMITE_MAXIMO} números separados por coma."
            raise ValidacionError(details={"campos": {"ids": error}})
        ids = {int(i) for i in pedidos}
        return ok(busqueda.variantes_por_id(db.session, ids, ver_costos=_ver_costos()))
    texto = (request.args.get("q") or "").strip()
    errores = {}
    if not texto:
        errores["q"] = "Escribí qué buscar."
    elif len(texto) > busqueda.LONGITUD_MAXIMA:
        errores["q"] = f"Máximo {busqueda.LONGITUD_MAXIMA} caracteres."
    con_stock = request.args.get("con_stock", "0")
    if con_stock not in ("0", "1"):
        errores["con_stock"] = "Valores: 0, 1"
    limite = _entero_opcional("limite")
    if limite is None:
        limite = busqueda.LIMITE_DEFECTO
    elif not 1 <= limite <= busqueda.LIMITE_MAXIMO:
        errores["limite"] = f"Entre 1 y {busqueda.LIMITE_MAXIMO}."
    if errores:
        raise ValidacionError(details={"campos": errores})
    return ok(
        busqueda.buscar_variantes(
            db.session,
            texto,
            con_stock=con_stock == "1",
            limite=limite,
            ver_costos=_ver_costos(),
        )
    )


@bp.get("/variantes/<int:variante_id>")
@requiere_permiso("productos.ver")
def variantes_detalle(variante_id: int):
    variante = db.session.get(Variante, variante_id)
    if variante is None:
        raise NoEncontradoError("La variante no existe.")
    return ok(catalogo.serializar_variante(variante, ver_costos=_ver_costos()))


# ------------------------------------------------------------------ imagen
@bp.post("/productos/<int:producto_id>/imagen")
@requiere_permiso("productos.editar")
def productos_imagen_subir(producto_id: int):
    """multipart/form-data con el campo ``imagen``. Reemplaza la imagen anterior."""
    _producto(producto_id)
    db.session.rollback()
    archivo = request.files.get("imagen")
    if archivo is None:
        raise ValidacionError(details={"campos": {"imagen": ["Adjuntá una imagen."]}})
    contenido = imagenes.procesar(archivo.read())
    nuevo = imagenes.guardar(contenido)
    try:
        anterior = ejecutar_transaccion(
            lambda s: catalogo.asignar_imagen(s, producto_id, nuevo, actor_id=usuario_actual_id())
        )
    except Exception:
        imagenes.eliminar(nuevo)  # la base no cambió: no debe quedar un archivo huérfano
        raise
    imagenes.eliminar(anterior)
    return ok({"imagen_url": imagenes.url_publica(nuevo)})


@bp.delete("/productos/<int:producto_id>/imagen")
@requiere_permiso("productos.editar")
def productos_imagen_quitar(producto_id: int):
    _producto(producto_id)
    db.session.rollback()
    anterior = ejecutar_transaccion(
        lambda s: catalogo.asignar_imagen(s, producto_id, None, actor_id=usuario_actual_id())
    )
    imagenes.eliminar(anterior)
    return ok({"imagen_url": None})

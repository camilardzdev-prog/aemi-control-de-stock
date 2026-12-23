"""Proveedores y compras (permisos proveedores.* y compras.*)."""

from __future__ import annotations

from flask import request
from sqlalchemy import func, or_, select

from app.api.decoradores import idempotente
from app.api.parametros import rango_por_semanas
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.api.v1.ventas import clave_uuid
from app.errors import NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.models import Compra, DetalleCompra, Proveedor
from app.schemas import cargar
from app.schemas.operaciones import (
    AnulacionEsquema,
    AsociacionProductoEsquema,
    CompraNuevaEsquema,
    ProveedorActualizarEsquema,
    ProveedorEsquema,
)
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import compras, idempotencia, reservas, stock
from app.services.catalogo import patron_like


# ------------------------------------------------------------------ proveedores
@bp.get("/proveedores")
@requiere_permiso("proveedores.ver")
def proveedores_listar():
    consulta = select(Proveedor)
    texto = (request.args.get("q") or "").strip()[:100]
    if texto:
        patron = patron_like(texto)
        consulta = consulta.where(
            or_(
                Proveedor.nombre_comercial.like(patron, escape="\\"),
                Proveedor.razon_social.like(patron, escape="\\"),
                Proveedor.cuit == texto.replace("-", ""),
            )
        )
    activo = request.args.get("activo", "1")
    if activo in ("0", "1"):
        consulta = consulta.where(Proveedor.activo.is_(activo == "1"))
    consulta = consulta.order_by(
        *parametro_orden({"nombre": Proveedor.nombre_comercial}, "nombre"), Proveedor.id
    )
    return paginado(db.session, consulta, parametros_paginacion(), compras.serializar_proveedor)


@bp.get("/proveedores/<int:proveedor_id>")
@requiere_permiso("proveedores.ver")
def proveedores_detalle(proveedor_id: int):
    proveedor = db.session.get(Proveedor, proveedor_id)
    if proveedor is None:
        raise NoEncontradoError("El proveedor no existe.")
    datos = compras.serializar_proveedor(proveedor)
    datos["productos"] = compras.productos_del_proveedor(db.session, proveedor.id)
    if puede("compras.ver"):
        datos["compras"] = compras.resumen_compras_proveedor(db.session, proveedor.id)
    return ok(datos)


@bp.post("/proveedores")
@requiere_permiso("proveedores.editar")
@idempotente("proveedores.crear")
def proveedores_crear(payload, session):
    datos = cargar(ProveedorEsquema(), payload)
    proveedor = compras.crear_proveedor(session, datos, actor_id=usuario_actual_id())
    return 201, compras.serializar_proveedor(proveedor)


@bp.patch("/proveedores/<int:proveedor_id>")
@requiere_permiso("proveedores.editar")
@idempotente("proveedores.actualizar")
def proveedores_actualizar(payload, session, proveedor_id: int):
    cambios = cargar(ProveedorActualizarEsquema(), payload)
    proveedor = compras.actualizar_proveedor(
        session, proveedor_id, cambios, actor_id=usuario_actual_id()
    )
    return 200, compras.serializar_proveedor(proveedor)


@bp.post("/proveedores/<int:proveedor_id>/productos")
@requiere_permiso("proveedores.editar")
@idempotente("proveedores.asociar_producto")
def proveedores_asociar(payload, session, proveedor_id: int):
    datos = cargar(AsociacionProductoEsquema(), payload)
    compras.asociar_producto(
        session,
        proveedor_id,
        datos["producto_id"],
        datos.get("codigo_proveedor"),
        actor_id=usuario_actual_id(),
    )
    return 200, {"productos": compras.productos_del_proveedor(session, proveedor_id)}


@bp.delete("/proveedores/<int:proveedor_id>/productos/<int:producto_id>")
@requiere_permiso("proveedores.editar")
def proveedores_desasociar(proveedor_id: int, producto_id: int):
    from app.services.transacciones import ejecutar_transaccion

    db.session.rollback()
    ejecutar_transaccion(
        lambda s: compras.desasociar_producto(
            s, proveedor_id, producto_id, actor_id=usuario_actual_id()
        )
    )
    return ok({"productos": compras.productos_del_proveedor(db.session, proveedor_id)})


# ------------------------------------------------------------------ compras
@bp.post("/compras")
@requiere_permiso("compras.registrar")
@idempotente("compras.crear")
def compras_crear(payload, session):
    clave = clave_uuid()
    datos = cargar(CompraNuevaEsquema(), payload)
    if datos["actualizar_costos"] and not puede("productos.editar"):
        raise PermisoDenegadoError("Actualizar costos requiere permiso para editar productos.")
    compra = compras.crear_compra(
        session,
        datos,
        usuario_id=usuario_actual_id(),
        clave=clave,
        hash_payload=idempotencia.hash_payload(payload),
    )
    if puede("compras.ver"):
        return 201, compras.serializar_compra(session, compra)
    return 201, compras.serializar_compra_sin_costos(compra, len(datos["items"]))


@bp.get("/compras")
@requiere_permiso("compras.ver")
def compras_listar():
    lineas = (
        select(DetalleCompra.compra_id, func.count().label("cantidad_items"))
        .group_by(DetalleCompra.compra_id)
        .subquery()
    )
    consulta = (
        select(Compra, Proveedor.nombre_comercial, lineas.c.cantidad_items)
        .join(Proveedor, Proveedor.id == Compra.proveedor_id)
        .join(lineas, lineas.c.compra_id == Compra.id)
    )
    proveedor = request.args.get("proveedor_id")
    if proveedor:
        if not proveedor.isdigit():
            raise ValidacionError(
                details={"campos": {"proveedor_id": "Debe ser un número entero."}}
            )
        consulta = consulta.where(Compra.proveedor_id == int(proveedor))
    comprobante = (request.args.get("nro_comprobante") or "").strip()
    if comprobante:
        consulta = consulta.where(Compra.nro_comprobante == comprobante)
    estado = request.args.get("estado")
    if estado:
        if estado not in ("confirmada", "anulada"):
            raise ValidacionError(details={"campos": {"estado": "Valores: confirmada, anulada"}})
        consulta = consulta.where(Compra.estado == estado)
    # semanas=N (últimas N semanas) o desde/hasta, en la zona horaria del negocio.
    zona = stock.zona_horaria_negocio(db.session)
    inicio, fin = stock.rango_utc(*rango_por_semanas(zona), zona)
    if inicio:
        consulta = consulta.where(Compra.fecha >= inicio)
    if fin:
        consulta = consulta.where(Compra.fecha < fin)
    orden = {"fecha": Compra.fecha, "numero": Compra.numero, "total": Compra.total}
    consulta = consulta.order_by(*parametro_orden(orden, "-numero"), Compra.id.desc())
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: {
            "id": f[0].id,
            "numero": f[0].numero,
            "fecha": f[0].fecha,
            "nro_comprobante": f[0].nro_comprobante,
            "proveedor": {"id": f[0].proveedor_id, "nombre_comercial": f[1]},
            "items": int(f[2]),
            "total": f[0].total,
            "estado": f[0].estado,
        },
        escalares=False,
    )


@bp.get("/compras/<int:compra_id>")
@requiere_permiso("compras.ver")
def compras_detalle(compra_id: int):
    compra = db.session.get(Compra, compra_id)
    if compra is None:
        raise NoEncontradoError("La compra no existe.")
    return ok(compras.serializar_compra(db.session, compra))


@bp.post("/compras/<int:compra_id>/anular")
@requiere_permiso("compras.anular")
@idempotente("compras.anular")
def compras_anular(payload, session, compra_id: int):
    datos = cargar(AnulacionEsquema(), payload)
    compra = compras.anular_compra(
        session, compra_id, datos["motivo"], usuario_id=usuario_actual_id()
    )
    datos = compras.serializar_compra(session, compra)
    datos["reservas_comprometidas"] = reservas.comprometidas(
        session, [i["variante_id"] for i in datos["items"]]
    )
    return 200, datos

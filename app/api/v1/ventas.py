"""Ventas: registro (ventas.registrar), consulta (ventas.ver) y anulación (ventas.anular)."""

from __future__ import annotations

import re

from flask import request

from app.api.decoradores import HEADER_CLAVE, idempotente
from app.api.parametros import id_de, opcion_de, periodo_pedido
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Venta
from app.models.venta import ESTADOS_VENTA, METODOS_PAGO
from app.schemas import cargar
from app.schemas.operaciones import AnulacionEsquema, VentaNuevaEsquema
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import idempotencia, ventas

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def clave_uuid() -> str:
    """Ventas y compras guardan la clave en su propia fila (CHAR(36)): debe ser un UUID."""
    clave = request.headers.get(HEADER_CLAVE, "")
    if not _UUID.match(clave):
        raise ValidacionError(
            "Para ventas y compras, Idempotency-Key debe ser un UUID.",
            code="clave_idempotencia_invalida",
        )
    return clave.lower()


@bp.post("/ventas")
@requiere_permiso("ventas.registrar")
@idempotente("ventas.crear")
def ventas_crear(payload, session):
    clave = clave_uuid()
    datos = cargar(VentaNuevaEsquema(), payload)
    datos["descuento"] = datos.get("descuento") or ventas.CERO
    venta = ventas.crear_venta(
        session,
        datos,
        idempotencia.Operacion(usuario_actual_id(), clave, idempotencia.hash_payload(payload)),
        ventas.Autorizacion(
            elegir_lista=puede("precios.editar"),
            vender_a_credito=puede("ventas.credito"),
            superar_tope_descuento=puede("precios.editar"),
        ),
    )
    return 201, ventas.serializar(session, venta, ver_costos=puede("productos.ver_costos"))


@bp.post("/ventas/<int:venta_id>/anular")
@requiere_permiso("ventas.anular")
@idempotente("ventas.anular")
def ventas_anular(payload, session, venta_id: int):
    datos = cargar(AnulacionEsquema(), payload)
    venta = ventas.anular_venta(session, venta_id, datos["motivo"], usuario_id=usuario_actual_id())
    return 200, ventas.serializar(session, venta, ver_costos=puede("productos.ver_costos"))


def ventas_filtradas():
    """Consulta de ventas con los filtros del request (usada también al exportar)."""
    filtros = ventas.Filtros(
        estado=opcion_de("estado", ESTADOS_VENTA),
        metodo_pago=opcion_de("metodo_pago", METODOS_PAGO),
        usuario_id=id_de("usuario_id"),
        numero=id_de("numero"),
        cliente_id=id_de("cliente_id"),
        cliente_nombre=(request.args.get("q") or "").strip()[:120],
        periodo=periodo_pedido(),
    )
    return ventas.consulta(filtros, orden=parametro_orden(ventas.ORDEN, "-numero"))


@bp.get("/ventas")
@requiere_permiso("ventas.ver")
def ventas_listar():
    consulta = ventas_filtradas()
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: ventas.serializar_resumen(f[0], f[1]),
        escalares=False,
    )


@bp.get("/ventas/<int:venta_id>")
@requiere_permiso("ventas.ver")
def ventas_detalle(venta_id: int):
    venta = db.session.get(Venta, venta_id)
    if venta is None:
        raise NoEncontradoError("La venta no existe.")
    return ok(ventas.serializar(db.session, venta, ver_costos=puede("productos.ver_costos")))

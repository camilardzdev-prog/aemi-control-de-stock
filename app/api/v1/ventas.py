"""Ventas: registro (ventas.registrar), consulta (ventas.ver) y anulación (ventas.anular)."""

from __future__ import annotations

import re
from datetime import date

from flask import request
from sqlalchemy import select

from app.api.decoradores import HEADER_CLAVE, idempotente
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Usuario, Venta
from app.models.venta import ESTADOS_VENTA, METODOS_PAGO
from app.schemas import cargar
from app.schemas.operaciones import AnulacionEsquema, VentaNuevaEsquema
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import idempotencia, stock, ventas
from app.services.catalogo import patron_like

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
        usuario_id=usuario_actual_id(),
        clave=clave,
        hash_payload=idempotencia.hash_payload(payload),
    )
    return 201, ventas.serializar(session, venta, ver_costos=puede("productos.ver_costos"))


@bp.post("/ventas/<int:venta_id>/anular")
@requiere_permiso("ventas.anular")
@idempotente("ventas.anular")
def ventas_anular(payload, session, venta_id: int):
    datos = cargar(AnulacionEsquema(), payload)
    venta = ventas.anular_venta(session, venta_id, datos["motivo"], usuario_id=usuario_actual_id())
    return 200, ventas.serializar(session, venta, ver_costos=puede("productos.ver_costos"))


def _fecha(nombre: str) -> date | None:
    valor = request.args.get(nombre)
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Formato AAAA-MM-DD."}}) from None


def ventas_filtradas():
    """Consulta de ventas con los filtros del request (usada también al exportar)."""
    consulta = select(Venta, Usuario.nombre).join(Usuario, Usuario.id == Venta.usuario_id)
    filtros = {"estado": ESTADOS_VENTA, "metodo_pago": METODOS_PAGO}
    for nombre, validos in filtros.items():
        valor = request.args.get(nombre)
        if valor:
            if valor not in validos:
                raise ValidacionError(
                    details={"campos": {nombre: f"Valores: {', '.join(validos)}"}}
                )
            consulta = consulta.where(getattr(Venta, nombre) == valor)
    for nombre, columna in (("usuario_id", Venta.usuario_id), ("numero", Venta.numero)):
        valor = request.args.get(nombre)
        if valor:
            if not valor.isdigit():
                raise ValidacionError(details={"campos": {nombre: "Debe ser un número entero."}})
            consulta = consulta.where(columna == int(valor))
    texto = (request.args.get("q") or "").strip()[:120]
    if texto:
        consulta = consulta.where(Venta.cliente_nombre.like(patron_like(texto), escape="\\"))

    desde, hasta = _fecha("desde"), _fecha("hasta")
    if desde and hasta and desde > hasta:
        raise ValidacionError(details={"campos": {"desde": "Debe ser anterior o igual a 'hasta'."}})
    inicio, fin = stock.rango_utc(desde, hasta, stock.zona_horaria_negocio(db.session))
    if inicio:
        consulta = consulta.where(Venta.fecha >= inicio)
    if fin:
        consulta = consulta.where(Venta.fecha < fin)

    orden = {"fecha": Venta.fecha, "numero": Venta.numero, "total": Venta.total}
    consulta = consulta.order_by(*parametro_orden(orden, "-numero"), Venta.id.desc())
    return consulta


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

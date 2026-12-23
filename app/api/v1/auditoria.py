"""Consulta de la auditoría, con los costos ocultos para quien no puede verlos."""

from __future__ import annotations

import ipaddress

from flask import request
from sqlalchemy import select

from app.api.parametros import rango_por_semanas
from app.api.respuestas import paginado, parametros_paginacion
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db
from app.models import Auditoria, Usuario
from app.security.permisos import puede, requiere_permiso
from app.services import stock
from app.services.catalogo import patron_like


def _ip(binaria: bytes | None) -> str | None:
    if not binaria:
        return None
    try:
        return str(ipaddress.ip_address(binaria))
    except ValueError:
        return None


# Datos de costo que pueden aparecer en la auditoría (antes/después de un cambio).
CLAVES_COSTO = frozenset(
    {
        "precio_compra",
        "costo_unitario",
        "costo_total",
        "margen",
        "margen_porcentaje",
        "valor_inventario_costo",
        "valor_costo",
    }
)
OCULTO = "[oculto: requiere permiso para ver costos]"


def _sin_costos(valor, *, entidad: str):
    """Copia de los datos de auditoría sin costos ni márgenes (para roles como Auditor).

    En una compra, el total también es un costo.
    """
    if isinstance(valor, dict):
        return {
            k: (
                OCULTO
                if k in CLAVES_COSTO or (entidad == "compra" and k == "total")
                else _sin_costos(v, entidad=entidad)
            )
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [_sin_costos(v, entidad=entidad) for v in valor]
    return valor


@bp.get("/auditoria")
@requiere_permiso("auditoria.ver")
def auditoria_listar():
    consulta = select(Auditoria, Usuario.nombre).outerjoin(
        Usuario, Usuario.id == Auditoria.usuario_id
    )
    accion = (request.args.get("accion") or "").strip()[:60]
    if accion:
        consulta = consulta.where(
            Auditoria.accion.like(patron_like(accion, prefijo=True), escape="\\")
        )
    entidad = (request.args.get("entidad") or "").strip()[:60]
    if entidad:
        consulta = consulta.where(Auditoria.entidad == entidad)
    for parametro, columna in (
        ("usuario_id", Auditoria.usuario_id),
        ("entidad_id", Auditoria.entidad_id),  # p. ej. todo lo que le pasó a la venta 15
    ):
        valor = request.args.get(parametro)
        if valor:
            if not valor.isdigit():
                raise ValidacionError(details={"campos": {parametro: "Debe ser un número entero."}})
            consulta = consulta.where(columna == int(valor))
    zona = stock.zona_horaria_negocio(db.session)
    inicio, fin = stock.rango_utc(*rango_por_semanas(zona), zona)
    if inicio:
        consulta = consulta.where(Auditoria.fecha >= inicio)
    if fin:
        consulta = consulta.where(Auditoria.fecha < fin)
    consulta = consulta.order_by(Auditoria.id.desc())
    ver_costos = puede("productos.ver_costos")

    def datos(registro: Auditoria, valor):
        return valor if ver_costos else _sin_costos(valor, entidad=registro.entidad)

    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: {
            "id": f[0].id,
            "fecha": f[0].fecha,
            "usuario": {"id": f[0].usuario_id, "nombre": f[1]} if f[0].usuario_id else None,
            "accion": f[0].accion,
            "entidad": f[0].entidad,
            "entidad_id": f[0].entidad_id,
            "datos_antes": datos(f[0], f[0].datos_antes),
            "datos_despues": datos(f[0], f[0].datos_despues),
            "ip": _ip(f[0].ip),
            "request_id": f[0].request_id,
        },
        escalares=False,
    )

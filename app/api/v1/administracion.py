"""Auditoría (con filtro por semanas), avisos por correo y retención configurable."""

from __future__ import annotations

import ipaddress

from flask import request
from marshmallow import fields, validate
from sqlalchemy import select

from app.api.decoradores import idempotente
from app.api.fechas import rango_por_semanas
from app.api.respuestas import ok, paginado, parametros_paginacion
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db
from app.models import Auditoria, Usuario
from app.schemas import EsquemaBase, cargar
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import avisos, correo, retencion, stock
from app.services.catalogo import patron_like
from app.services.transacciones import ejecutar_transaccion


def _ip(binaria: bytes | None) -> str | None:
    if not binaria:
        return None
    try:
        return str(ipaddress.ip_address(binaria))
    except ValueError:
        return None


# ------------------------------------------------------------------ auditoría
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
    usuario = request.args.get("usuario_id")
    if usuario:
        if not usuario.isdigit():
            raise ValidacionError(details={"campos": {"usuario_id": "Debe ser un número entero."}})
        consulta = consulta.where(Auditoria.usuario_id == int(usuario))
    zona = stock.zona_horaria_negocio(db.session)
    inicio, fin = stock.rango_utc(*rango_por_semanas(zona), zona)
    if inicio:
        consulta = consulta.where(Auditoria.fecha >= inicio)
    if fin:
        consulta = consulta.where(Auditoria.fecha < fin)
    consulta = consulta.order_by(Auditoria.id.desc())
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
            "datos_antes": f[0].datos_antes,
            "datos_despues": f[0].datos_despues,
            "ip": _ip(f[0].ip),
            "request_id": f[0].request_id,
        },
        escalares=False,
    )


# ------------------------------------------------------------------ avisos por correo
class ConfiguracionAvisosEsquema(EsquemaBase):
    activo = fields.Boolean(required=True, truthy={True}, falsy={False})
    destinatarios_stock = fields.List(
        fields.String(validate=validate.Length(max=190)),
        required=True,
        validate=validate.Length(max=50),
    )
    responder_a = fields.String(allow_none=True, validate=validate.Length(max=190))


@bp.get("/configuracion/correo")
@requiere_permiso("configuracion.administrar")
def configuracion_correo():
    return ok({"correo": correo.estado(), "avisos": avisos.obtener_configuracion(db.session)})


@bp.put("/configuracion/avisos")
@requiere_permiso("configuracion.administrar")
@idempotente("avisos.configurar")
def configuracion_avisos_guardar(payload, session):
    datos = cargar(ConfiguracionAvisosEsquema(), payload)
    return 200, avisos.guardar_configuracion(session, datos, actor_id=usuario_actual_id())


@bp.get("/avisos/stock/vista-previa")
@requiere_permiso("configuracion.administrar")
def avisos_stock_vista_previa():
    return ok(avisos.vista_previa(avisos.armar_aviso_stock(db.session)))


@bp.post("/avisos/stock/enviar")
@requiere_permiso("configuracion.administrar")
@idempotente("avisos.stock")
def avisos_stock_enviar(payload, session):
    mensaje = avisos.armar_aviso_stock(session)
    if mensaje is None:
        return 200, {"enviado": False, "motivo": "No hay productos agotados ni con stock bajo."}
    return 200, avisos.enviar_y_auditar(
        session, mensaje, tipo="stock", usuario_id=usuario_actual_id()
    )


@bp.get("/avisos/reposicion/<int:proveedor_id>/vista-previa")
@requiere_permiso("configuracion.administrar")
def avisos_reposicion_vista_previa(proveedor_id: int):
    return ok(avisos.vista_previa(avisos.armar_pedido_reposicion(db.session, proveedor_id)))


@bp.post("/avisos/reposicion/<int:proveedor_id>/enviar")
@requiere_permiso("configuracion.administrar")
@idempotente("avisos.reposicion")
def avisos_reposicion_enviar(payload, session, proveedor_id: int):
    mensaje = avisos.armar_pedido_reposicion(session, proveedor_id)
    return 200, avisos.enviar_y_auditar(
        session, mensaje, tipo="reposicion", usuario_id=usuario_actual_id()
    )


# ------------------------------------------------------------------ retención
@bp.get("/configuracion/retencion")
@requiere_permiso("configuracion.administrar")
def retencion_ver():
    return ok(
        {
            **retencion.obtener(db.session),
            "nunca_se_borran": ["movimientos", "ventas", "compras", "auditoria"],
        }
    )


@bp.put("/configuracion/retencion")
@requiere_permiso("configuracion.administrar")
@idempotente("retencion.configurar")
def retencion_guardar(payload, session):
    if not isinstance(payload, dict):
        raise ValidacionError("El cuerpo debe ser un objeto JSON.")
    return 200, retencion.guardar(session, payload, actor_id=usuario_actual_id())


@bp.post("/configuracion/retencion/depurar")
@requiere_permiso("configuracion.administrar")
def retencion_depurar():
    simular = request.args.get("simular") == "1"
    db.session.rollback()
    return ok(ejecutar_transaccion(lambda s: retencion.depurar(s, simular=simular)))

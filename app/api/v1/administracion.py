"""Auditoría (con filtro por semanas), avisos por correo, correo de prueba, resumen diario
de ventas y retención configurable."""

from __future__ import annotations

import ipaddress
from datetime import date

from flask import request
from marshmallow import fields, validate
from sqlalchemy import select

from app.api.decoradores import idempotente
from app.api.fechas import rango_por_semanas
from app.api.respuestas import ok, paginado, parametros_paginacion
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db, limiter
from app.models import Auditoria, Usuario
from app.schemas import EsquemaBase, cargar
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import avisos, correo, resumen_diario, retencion, stock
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


# ------------------------------------------------------------------ correo de prueba
class PruebaCorreoEsquema(EsquemaBase):
    para = fields.String(required=True, validate=validate.Length(min=3, max=190))


@bp.post("/configuracion/correo/prueba")
@requiere_permiso("configuracion.administrar")
@limiter.limit("5 per minute")  # cada prueba puede ser un envío real: sin ráfagas
@idempotente("correo.prueba")
def correo_prueba(payload, session):
    datos = cargar(PruebaCorreoEsquema(), payload)
    return 200, avisos.enviar_prueba(session, datos["para"], usuario_id=usuario_actual_id())


# ------------------------------------------------------------------ resumen diario de ventas
class ResumenDiarioEsquema(EsquemaBase):
    activo = fields.Boolean(required=True, truthy={True}, falsy={False})
    destinatarios = fields.List(
        fields.String(validate=validate.Length(max=190)),
        required=True,
        validate=validate.Length(max=50),
    )


class EnviarResumenEsquema(EsquemaBase):
    fecha = fields.Date(load_default=None)
    forzar = fields.Boolean(load_default=False, truthy={True}, falsy={False})


def _fecha_resumen(valor: date | None) -> date:
    fecha = valor or resumen_diario.dia_por_defecto(db.session)
    hoy = resumen_diario.dia_por_defecto(db.session).toordinal() + 1
    if fecha.toordinal() > hoy:
        raise ValidacionError(details={"campos": {"fecha": ["No puede ser una fecha futura."]}})
    return fecha


@bp.get("/configuracion/resumen-diario")
@requiere_permiso("configuracion.administrar")
def resumen_diario_ver():
    return ok(
        {
            **resumen_diario.obtener_configuracion(db.session),
            "audiencias": resumen_diario.destinatarios_por_audiencia(db.session),
        }
    )


@bp.put("/configuracion/resumen-diario")
@requiere_permiso("configuracion.administrar")
@idempotente("resumen_diario.configurar")
def resumen_diario_guardar(payload, session):
    datos = cargar(ResumenDiarioEsquema(), payload)
    return 200, resumen_diario.guardar_configuracion(session, datos, actor_id=usuario_actual_id())


@bp.get("/resumen-diario/vista-previa")
@requiere_permiso("configuracion.administrar")
def resumen_diario_vista_previa():
    valor = request.args.get("fecha")
    try:
        fecha = date.fromisoformat(valor) if valor else None
    except ValueError:
        raise ValidacionError(details={"campos": {"fecha": ["Formato AAAA-MM-DD."]}}) from None
    return ok(resumen_diario.vista_previa(db.session, _fecha_resumen(fecha)))


@bp.post("/resumen-diario/enviar")
@requiere_permiso("configuracion.administrar")
@limiter.limit("5 per minute")
@idempotente("resumen_diario.enviar")
def resumen_diario_enviar(payload, session):
    datos = cargar(EnviarResumenEsquema(), payload or {})
    return 200, resumen_diario.enviar(
        session,
        _fecha_resumen(datos["fecha"]),
        forzar=datos["forzar"],
        usuario_id=usuario_actual_id(),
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

"""Correos del sistema: avisos de stock, pedidos de reposición, prueba y resumen diario."""

from __future__ import annotations

from datetime import date

from marshmallow import fields, validate

from app.api.decoradores import idempotente
from app.api.parametros import FECHA_MINIMA, fecha_de
from app.api.respuestas import ok
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db, limiter
from app.schemas import EsquemaBase, cargar
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import avisos, correo, resumen_diario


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
    fecha = fields.Date(
        load_default=None, validate=validate.Range(min=FECHA_MINIMA, error="Fecha fuera de rango.")
    )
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
    return ok(resumen_diario.vista_previa(db.session, _fecha_resumen(fecha_de("fecha"))))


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

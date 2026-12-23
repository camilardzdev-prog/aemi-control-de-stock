"""Datos del negocio, logo, moneda, políticas comerciales y retención."""

from __future__ import annotations

from flask import request
from marshmallow import fields, validate

from app.api.decoradores import idempotente
from app.api.respuestas import ok
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db
from app.schemas import Dinero, EsquemaBase, cargar
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import imagenes, negocio, politicas, retencion
from app.services.transacciones import ejecutar_transaccion


# ------------------------------------------------------------------ negocio y moneda
class NegocioEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(max=160))
    cuit = fields.String(allow_none=True, validate=validate.Length(max=20))


class MonedaEsquema(EsquemaBase):
    codigo = fields.String(required=True, validate=validate.Length(max=3))
    simbolo = fields.String(required=True, validate=validate.Length(max=5))


@bp.get("/configuracion/negocio")
@requiere_permiso("configuracion.administrar")
def negocio_ver():
    return ok(negocio.obtener(db.session))


@bp.put("/configuracion/negocio")
@requiere_permiso("configuracion.administrar")
@idempotente("configuracion.negocio")
def negocio_guardar(payload, session):
    datos = cargar(NegocioEsquema(), payload)
    return 200, negocio.actualizar_negocio(session, datos, actor_id=usuario_actual_id())


def _cambiar_logo(relativo: str | None):
    """Vincula el logo nuevo y recién después borra el anterior."""
    try:
        anterior = ejecutar_transaccion(
            lambda s: negocio.asignar_logo(s, relativo, actor_id=usuario_actual_id())
        )
    except Exception:
        imagenes.eliminar(relativo)  # la base no cambió: no debe quedar un archivo huérfano
        raise
    imagenes.eliminar(anterior)
    return ok({"logo_url": imagenes.url_publica(relativo)})


@bp.post("/configuracion/negocio/logo")
@requiere_permiso("configuracion.administrar")
def negocio_logo_subir():
    """multipart/form-data con el campo ``imagen``. Reemplaza el logo anterior."""
    archivo = request.files.get("imagen")
    if archivo is None:
        raise ValidacionError(details={"campos": {"imagen": ["Adjuntá una imagen."]}})
    contenido = imagenes.procesar(archivo.read(), lado=imagenes.LADO_LOGO)
    return _cambiar_logo(imagenes.guardar(contenido, "negocio"))


@bp.delete("/configuracion/negocio/logo")
@requiere_permiso("configuracion.administrar")
def negocio_logo_quitar():
    return _cambiar_logo(None)


@bp.put("/configuracion/moneda")
@requiere_permiso("configuracion.administrar")
@idempotente("configuracion.moneda")
def moneda_guardar(payload, session):
    datos = cargar(MonedaEsquema(), payload)
    return 200, negocio.actualizar_moneda(session, datos, actor_id=usuario_actual_id())


# ------------------------------------------------------------------ políticas comerciales
class PoliticasEsquema(EsquemaBase):
    descuento_maximo_porcentaje = Dinero(
        required=True, allow_none=True, validate=validate.Range(max=100, error="Entre 0 y 100.")
    )
    liberar_reservas_vencidas = fields.Boolean(required=True, truthy={True}, falsy={False})


@bp.get("/configuracion/politicas")
@requiere_permiso("configuracion.administrar")
def politicas_ver():
    return ok(politicas.obtener(db.session))


@bp.put("/configuracion/politicas")
@requiere_permiso("configuracion.administrar")
@idempotente("politicas.configurar")
def politicas_guardar(payload, session):
    datos = cargar(PoliticasEsquema(), payload)
    return 200, politicas.guardar(session, datos, actor_id=usuario_actual_id())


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

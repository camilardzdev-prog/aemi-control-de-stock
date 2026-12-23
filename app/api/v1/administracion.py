"""Auditoría (con filtro por semanas), avisos por correo, correo de prueba, resumen diario
de ventas y retención configurable."""

from __future__ import annotations

import ipaddress
from datetime import date

from flask import request
from marshmallow import fields, validate
from sqlalchemy import select

from app.api.decoradores import idempotente
from app.api.parametros import FECHA_MINIMA, fecha_de, rango_por_semanas
from app.api.respuestas import ok, paginado, parametros_paginacion
from app.api.v1 import bp
from app.errors import ValidacionError
from app.extensions import db, limiter
from app.models import Auditoria, Usuario
from app.schemas import Dinero, EsquemaBase, cargar
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import (
    avisos,
    correo,
    imagenes,
    negocio,
    politicas,
    resumen_diario,
    retencion,
    stock,
)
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

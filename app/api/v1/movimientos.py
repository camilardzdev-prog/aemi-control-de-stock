"""Movimientos de stock: carga manual, conteo físico, historial y conciliación."""

from __future__ import annotations

from datetime import UTC, date, datetime

from flask import request
from sqlalchemy import or_

from app.api.decoradores import HEADER_CLAVE, idempotente
from app.api.fechas import rango_por_semanas
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.models import MovimientoStock, Producto, Variante
from app.models.movimiento import TIPOS_MOVIMIENTO
from app.schemas import cargar
from app.schemas.movimientos import ConteoEsquema, MovimientoNuevoEsquema
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import conciliacion, stock
from app.services.catalogo import patron_like


def _puede_registrar_algun_tipo() -> bool:
    return any(puede(p) for p in set(stock.TIPOS_MANUALES.values()))


@bp.post("/movimientos")
@idempotente("movimientos.registrar")
def movimientos_registrar(payload, session):
    # Permiso según el tipo: entrada_compra -> compras.registrar; el resto -> stock.ajustar.
    if not _puede_registrar_algun_tipo():
        raise PermisoDenegadoError()
    datos = cargar(MovimientoNuevoEsquema(), payload)
    if not puede(stock.TIPOS_MANUALES[datos["tipo"]]):
        raise PermisoDenegadoError("Tu rol no permite registrar este tipo de movimiento.")
    movimientos = stock.registrar_lote(
        session,
        tipo=datos["tipo"],
        motivo=datos["motivo"],
        items=datos["items"],
        usuario_id=usuario_actual_id(),
        clave_operacion=request.headers[HEADER_CLAVE],
    )
    return 201, {
        "tipo": datos["tipo"],
        "movimientos": [
            {
                "id": m.id,
                "variante_id": m.variante_id,
                "cantidad": m.cantidad,
                "stock_anterior": m.stock_anterior,
                "stock_posterior": m.stock_posterior,
            }
            for m in movimientos
        ],
    }


@bp.post("/movimientos/conteo")
@requiere_permiso("stock.ajustar")
@idempotente("movimientos.conteo")
def movimientos_conteo(payload, session):
    datos = cargar(ConteoEsquema(), payload)
    movimiento, anterior, contado = stock.registrar_conteo(
        session,
        variante_id=datos["variante_id"],
        cantidad_contada=datos["cantidad_contada"],
        motivo=datos["motivo"],
        usuario_id=usuario_actual_id(),
        clave_operacion=request.headers[HEADER_CLAVE],
    )
    return 200, {
        "variante_id": datos["variante_id"],
        "stock_anterior": anterior,
        "cantidad_contada": contado,
        "diferencia": contado - anterior,
        "movimiento_id": movimiento.id if movimiento else None,
    }


def _fecha(nombre: str) -> date | None:
    valor = request.args.get(nombre)
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Formato AAAA-MM-DD."}}) from None


def _entero(nombre: str) -> int | None:
    valor = request.args.get(nombre)
    if not valor:
        return None
    try:
        return int(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Debe ser un número entero."}}) from None


def historial_filtrado():
    """Consulta del historial con los filtros del request (usada también al exportar)."""
    consulta = stock.consulta_historial()

    tipos = [t for t in (request.args.get("tipo") or "").split(",") if t]
    desconocidos = set(tipos) - set(TIPOS_MOVIMIENTO)
    if desconocidos:
        raise ValidacionError(
            details={"campos": {"tipo": f"Desconocidos: {', '.join(sorted(desconocidos))}"}}
        )
    if tipos:
        consulta = consulta.where(MovimientoStock.tipo.in_(tipos))

    for parametro, columna in (
        ("variante_id", MovimientoStock.variante_id),
        ("producto_id", Variante.producto_id),
        ("usuario_id", MovimientoStock.usuario_id),
    ):
        valor = _entero(parametro)
        if valor is not None:
            consulta = consulta.where(columna == valor)

    texto = (request.args.get("q") or "").strip()
    if len(texto) > 100:
        raise ValidacionError(details={"campos": {"q": "Máximo 100 caracteres."}})
    if texto:
        consulta = consulta.where(
            or_(
                Variante.sku.like(patron_like(texto, prefijo=True), escape="\\"),
                Producto.nombre.like(patron_like(texto), escape="\\"),
                MovimientoStock.motivo.like(patron_like(texto), escape="\\"),
            )
        )

    zona = stock.zona_horaria_negocio(db.session)
    inicio, fin = stock.rango_utc(*rango_por_semanas(zona), zona)
    if inicio:
        consulta = consulta.where(MovimientoStock.fecha >= inicio)
    if fin:
        consulta = consulta.where(MovimientoStock.fecha < fin)

    orden = {
        "fecha": MovimientoStock.fecha,
        "id": MovimientoStock.id,
        "cantidad": MovimientoStock.cantidad,
    }
    consulta = consulta.order_by(*parametro_orden(orden, "-fecha"), MovimientoStock.id.desc())
    return consulta


@bp.get("/movimientos")
@requiere_permiso("movimientos.ver")
def movimientos_historial():
    consulta = historial_filtrado()
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: stock.serializar_movimiento(f[0], f[1], f[2], f.usuario_nombre),
        escalares=False,
    )


@bp.get("/movimientos/<int:movimiento_id>")
@requiere_permiso("movimientos.ver")
def movimientos_detalle(movimiento_id: int):
    fila = db.session.execute(
        stock.consulta_historial().where(MovimientoStock.id == movimiento_id)
    ).first()
    if fila is None:
        raise NoEncontradoError("El movimiento no existe.")
    return ok(stock.serializar_movimiento(fila[0], fila[1], fila[2], fila.usuario_nombre))


@bp.get("/stock/conciliacion")
@requiere_permiso("movimientos.ver")
def stock_conciliacion():
    """Verifica que el stock de cada variante sea igual a la suma de sus movimientos."""
    with db.engine.connect() as conexion:
        resultado = conciliacion.verificar(conexion)
        revisadas = conexion.exec_driver_sql("SELECT COUNT(*) FROM variantes").scalar()
    return ok(
        {
            "ok": not resultado["saldos_descuadrados"] and not resultado["cadena_rota"],
            "variantes_revisadas": revisadas,
            "saldos_descuadrados": resultado["saldos_descuadrados"],
            "cadena_rota": resultado["cadena_rota"],
            "revisado_en": datetime.now(UTC),
        }
    )

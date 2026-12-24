"""Único punto de la aplicación que registra movimientos de stock.

``variantes.stock_actual`` no se escribe desde Python: lo actualiza un trigger al insertar el
movimiento. Las variantes se bloquean siempre por id ascendente, para que dos lotes con los mismos
productos no queden en deadlock. Una variante desactivada solo admite salidas.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import ColumnElement, Row, Select, or_, select
from sqlalchemy.orm import Session

from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import Configuracion, MovimientoStock, Producto, Usuario, Variante
from app.models.movimiento import REFERENCIAS, TIPOS_ENTRADA, TIPOS_SALIDA
from app.services import auditoria
from app.services.filtros import Periodo, patron_like

SIGNO_POR_TIPO = {**dict.fromkeys(TIPOS_ENTRADA, 1), **dict.fromkeys(TIPOS_SALIDA, -1)}

# Tipo manual -> permiso requerido
TIPOS_MANUALES: dict[str, str] = {
    "entrada_compra": "compras.registrar",
    "ajuste_positivo": "stock.ajustar",
    "ajuste_negativo": "stock.ajustar",
    "perdida": "stock.ajustar",
    "danado": "stock.ajustar",
    "devolucion_cliente": "stock.ajustar",
    "devolucion_proveedor": "stock.ajustar",
}

ETIQUETAS = {
    "stock_inicial": "Stock inicial",
    "entrada_compra": "Entrada por compra",
    "salida_venta": "Salida por venta",
    "anulacion_venta": "Anulación de venta",
    "ajuste_positivo": "Ajuste positivo",
    "ajuste_negativo": "Ajuste negativo",
    "perdida": "Pérdida",
    "danado": "Producto dañado",
    "devolucion_cliente": "Devolución de cliente",
    "devolucion_proveedor": "Devolución a proveedor",
}

MAX_ITEMS_LOTE = 200
PREFIJO_CONTEO = "Conteo físico: "


class ItemMovimiento(TypedDict):
    variante_id: int
    cantidad: int


# ------------------------------------------------------------------ primitivas
def bloquear_variante(session: Session, variante_id: int) -> Variante:
    variante = session.execute(
        select(Variante)
        .where(Variante.id == variante_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if variante is None:
        raise NoEncontradoError("La variante no existe.")
    return variante


def bloquear_variantes(session: Session, ids: list[int]) -> dict[int, Variante]:
    """Bloquea varias variantes en orden ascendente de id (previene deadlocks)."""
    filas = session.execute(
        select(Variante)
        .where(Variante.id.in_(sorted(set(ids))))
        .order_by(Variante.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalars()
    return {v.id: v for v in filas}


def registrar_movimiento(
    session: Session,
    *,
    variante_id: int,
    tipo: str,
    cantidad: int,
    motivo: str,
    usuario_id: int,
    clave_idempotencia: str,
    referencia_tipo: str | None = None,
    referencia_id: int | None = None,
) -> MovimientoStock:
    if tipo not in SIGNO_POR_TIPO:
        raise ValidacionError(f"Tipo de movimiento desconocido: {tipo}")
    if isinstance(cantidad, bool) or not isinstance(cantidad, int) or cantidad <= 0:
        raise ValidacionError("La cantidad debe ser un entero mayor que cero.")
    if not motivo or not motivo.strip():
        raise ValidacionError("El motivo es obligatorio.")
    if referencia_tipo is not None and referencia_tipo not in REFERENCIAS:
        raise ValidacionError(f"Referencia desconocida: {referencia_tipo}")

    variante = bloquear_variante(session, variante_id)
    signo = SIGNO_POR_TIPO[tipo]
    anterior = variante.stock_actual
    posterior = anterior + signo * cantidad
    if posterior < 0:
        raise ConflictoError(
            "Stock insuficiente para esta operación.",
            code="stock_insuficiente",
            details={"variante_id": variante.id, "disponible": anterior, "solicitado": cantidad},
        )

    movimiento = MovimientoStock(
        variante_id=variante.id,
        usuario_id=usuario_id,
        tipo=tipo,
        signo=signo,
        cantidad=cantidad,
        stock_anterior=anterior,
        stock_posterior=posterior,
        motivo=motivo.strip()[:255],
        referencia_tipo=referencia_tipo,
        referencia_id=referencia_id,
        clave_idempotencia=clave_idempotencia,
    )
    session.add(movimiento)
    session.flush()
    session.refresh(variante)  # el trigger actualizó stock_actual en la base
    return movimiento


def _clave_movimiento(clave_operacion: str, usuario_id: int, variante_id: int) -> str:
    # Determinística y de largo fijo (la columna admite 80 caracteres).
    resumen = hashlib.sha256(f"{usuario_id}:{clave_operacion}".encode()).hexdigest()[:40]
    return f"manual:{resumen}:{variante_id}"


# ------------------------------------------------------------------ operaciones manuales
def registrar_lote(
    session: Session,
    *,
    tipo: str,
    motivo: str,
    items: list[ItemMovimiento],
    usuario_id: int,
    clave_operacion: str,
) -> list[MovimientoStock]:
    """Registra un lote de movimientos manuales del mismo tipo (todo o nada)."""
    if tipo not in TIPOS_MANUALES:
        raise ValidacionError(
            details={"campos": {"tipo": ["Tipo no permitido para carga manual."]}}
        )

    variantes = bloquear_variantes(session, [i["variante_id"] for i in items])
    errores: dict[int, dict] = {}
    for indice, item in enumerate(items):
        variante = variantes.get(item["variante_id"])
        if variante is None:
            errores[indice] = {"variante_id": ["La variante no existe."]}
        elif SIGNO_POR_TIPO[tipo] > 0 and not variante.activo:
            errores[indice] = {
                "variante_id": ["La variante está desactivada: solo admite salidas."]
            }
    if errores:
        raise ValidacionError(details={"campos": {"items": errores}})

    insuficientes = [
        {
            "indice": i,
            "variante_id": item["variante_id"],
            "sku": variantes[item["variante_id"]].sku,
            "disponible": variantes[item["variante_id"]].stock_actual,
            "solicitado": item["cantidad"],
        }
        for i, item in enumerate(items)
        if SIGNO_POR_TIPO[tipo] < 0
        and variantes[item["variante_id"]].stock_actual < item["cantidad"]
    ]
    if insuficientes:
        raise ConflictoError(
            "Stock insuficiente: no se registró ningún movimiento del lote.",
            code="stock_insuficiente",
            details={"items": insuficientes},
        )

    movimientos = []
    for item in sorted(items, key=lambda i: i["variante_id"]):
        movimientos.append(
            registrar_movimiento(
                session,
                variante_id=item["variante_id"],
                tipo=tipo,
                cantidad=item["cantidad"],
                motivo=motivo,
                usuario_id=usuario_id,
                clave_idempotencia=_clave_movimiento(
                    clave_operacion, usuario_id, item["variante_id"]
                ),
            )
        )
    auditoria.registrar(
        session,
        "stock.movimiento",
        "movimiento_stock",
        movimientos[0].id if len(movimientos) == 1 else None,
        despues={
            "tipo": tipo,
            "motivo": motivo,
            "items": [
                {
                    "variante_id": m.variante_id,
                    "cantidad": m.cantidad,
                    "stock_posterior": m.stock_posterior,
                }
                for m in movimientos
            ],
        },
        usuario_id=usuario_id,
    )
    return movimientos


def registrar_conteo(
    session: Session,
    *,
    variante_id: int,
    cantidad_contada: int,
    motivo: str,
    usuario_id: int,
    clave_operacion: str,
) -> tuple[MovimientoStock | None, int, int]:
    """Ajusta el stock a un conteo físico. Devuelve (movimiento o None, anterior, contado)."""
    variante = bloquear_variante(session, variante_id)
    anterior = variante.stock_actual
    diferencia = cantidad_contada - anterior
    if diferencia == 0:
        auditoria.registrar(
            session,
            "stock.conteo",
            "variante",
            variante.id,
            despues={"contado": cantidad_contada, "diferencia": 0, "motivo": motivo},
            usuario_id=usuario_id,
        )
        return None, anterior, cantidad_contada
    movimiento = registrar_movimiento(
        session,
        variante_id=variante.id,
        tipo="ajuste_positivo" if diferencia > 0 else "ajuste_negativo",
        cantidad=abs(diferencia),
        motivo=PREFIJO_CONTEO + motivo,
        usuario_id=usuario_id,
        clave_idempotencia=_clave_movimiento(clave_operacion, usuario_id, variante.id),
    )
    auditoria.registrar(
        session,
        "stock.conteo",
        "variante",
        variante.id,
        despues={
            "contado": cantidad_contada,
            "anterior": anterior,
            "diferencia": diferencia,
            "motivo": motivo,
        },
        usuario_id=usuario_id,
    )
    return movimiento, anterior, cantidad_contada


class ItemConteo(TypedDict):
    variante_id: int
    cantidad_contada: int
    stock_visto: int


def registrar_conteos(
    session: Session,
    *,
    motivo: str,
    items: list[ItemConteo],
    usuario_id: int,
    clave_operacion: str,
) -> list[dict]:
    """Ajusta varias variantes a lo contado (todo o nada).

    Si el stock ya no es el que se vio al contar, hubo ventas o ingresos en el medio y no se
    sabe si la cantidad los incluye: se rechaza, para volver a contar esas variantes.
    """
    variantes = bloquear_variantes(session, [i["variante_id"] for i in items])
    errores = {}
    for indice, item in enumerate(items):
        variante = variantes.get(item["variante_id"])
        if variante is None:
            errores[indice] = {"variante_id": ["La variante no existe."]}
        elif not variante.activo:
            errores[indice] = {"variante_id": ["La variante está desactivada."]}
    if errores:
        raise ValidacionError(details={"campos": {"items": errores}})

    cambiaron = [
        {
            "variante_id": item["variante_id"],
            "sku": variantes[item["variante_id"]].sku,
            "visto": item["stock_visto"],
            "stock": variantes[item["variante_id"]].stock_actual,
        }
        for item in items
        if variantes[item["variante_id"]].stock_actual != item["stock_visto"]
    ]
    if cambiaron:
        raise ConflictoError(
            "El stock cambió mientras se contaba: no se ajustó ningún producto.",
            code="stock_cambio",
            details={"items": cambiaron},
        )

    resultado = []
    for item in items:
        movimiento, anterior, contado = registrar_conteo(
            session,
            variante_id=item["variante_id"],
            cantidad_contada=item["cantidad_contada"],
            motivo=motivo,
            usuario_id=usuario_id,
            clave_operacion=clave_operacion,
        )
        resultado.append(
            {
                "variante_id": item["variante_id"],
                "sku": variantes[item["variante_id"]].sku,
                "stock_anterior": anterior,
                "cantidad_contada": contado,
                "diferencia": contado - anterior,
                "movimiento_id": movimiento.id if movimiento else None,
            }
        )
    return resultado


# ------------------------------------------------------------------ consultas
def zona_horaria_negocio(session: Session) -> ZoneInfo:
    config = session.get(Configuracion, "regional")
    nombre = (config.valor or {}).get("zona_horaria") if config else None
    try:
        return ZoneInfo(nombre or current_app.config["APP_TIMEZONE"])
    except Exception:  # noqa: BLE001 - configuración dañada: se usa la del entorno
        return ZoneInfo(current_app.config["APP_TIMEZONE"])


def rango_utc(
    desde: date | None, hasta: date | None, zona: ZoneInfo
) -> tuple[datetime | None, datetime | None]:
    """Fechas locales del negocio (inclusive) -> límites UTC naive [inicio, fin)."""

    def a_utc(d: date) -> datetime:
        return datetime.combine(d, time.min, tzinfo=zona).astimezone(UTC).replace(tzinfo=None)

    return (a_utc(desde) if desde else None, a_utc(hasta + timedelta(days=1)) if hasta else None)


type Fila = tuple[MovimientoStock, Variante, Producto, str]

ORDEN_HISTORIAL = {
    "fecha": MovimientoStock.fecha,
    "id": MovimientoStock.id,
    "cantidad": MovimientoStock.cantidad,
}


@dataclass(frozen=True)
class FiltrosHistorial:
    tipos: list[str]
    variante_id: int | None = None
    producto_id: int | None = None
    usuario_id: int | None = None
    texto: str = ""
    periodo: Periodo = Periodo()


def _consulta_historial() -> Select[*Fila]:
    return (
        select(MovimientoStock, Variante, Producto, Usuario.nombre.label("usuario_nombre"))
        .join(Variante, Variante.id == MovimientoStock.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .join(Usuario, Usuario.id == MovimientoStock.usuario_id)
    )


def historial(filtros: FiltrosHistorial, *, orden: list[ColumnElement[Any]]) -> Select[*Fila]:
    consulta = _consulta_historial()
    if filtros.tipos:
        consulta = consulta.where(MovimientoStock.tipo.in_(filtros.tipos))
    for columna, valor in (
        (MovimientoStock.variante_id, filtros.variante_id),
        (Variante.producto_id, filtros.producto_id),
        (MovimientoStock.usuario_id, filtros.usuario_id),
    ):
        if valor is not None:
            consulta = consulta.where(columna == valor)
    if filtros.texto:
        contiene = patron_like(filtros.texto)
        consulta = consulta.where(
            or_(
                Variante.sku.like(patron_like(filtros.texto, prefijo=True), escape="\\"),
                Producto.nombre.like(contiene, escape="\\"),
                MovimientoStock.motivo.like(contiene, escape="\\"),
            )
        )
    consulta = filtros.periodo.filtrar(consulta, MovimientoStock.fecha)
    return consulta.order_by(*orden, MovimientoStock.id.desc())


def ultimos_movimientos(session: Session, cantidad: int) -> Sequence[Row[*Fila]]:
    return session.execute(
        _consulta_historial().order_by(MovimientoStock.id.desc()).limit(cantidad)
    ).all()


def movimiento_por_id(session: Session, movimiento_id: int) -> Row[*Fila] | None:
    return session.execute(_consulta_historial().where(MovimientoStock.id == movimiento_id)).first()


def serializar_movimiento(
    movimiento: MovimientoStock, variante: Variante, producto: Producto, usuario_nombre: str
) -> dict:
    return {
        "id": movimiento.id,
        "fecha": movimiento.fecha,
        "tipo": movimiento.tipo,
        "tipo_etiqueta": ETIQUETAS.get(movimiento.tipo, movimiento.tipo),
        "cantidad": movimiento.cantidad,
        "cantidad_con_signo": movimiento.signo * movimiento.cantidad,
        "stock_anterior": movimiento.stock_anterior,
        "stock_posterior": movimiento.stock_posterior,
        "motivo": movimiento.motivo,
        "usuario": {"id": movimiento.usuario_id, "nombre": usuario_nombre},
        "variante": {"id": variante.id, "sku": variante.sku, "atributos": variante.atributos or {}},
        "producto": {"id": producto.id, "nombre": producto.nombre},
        "referencia": (
            {"tipo": movimiento.referencia_tipo, "id": movimiento.referencia_id}
            if movimiento.referencia_tipo
            else None
        ),
    }

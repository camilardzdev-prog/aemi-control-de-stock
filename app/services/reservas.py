"""Reservas de stock por pedidos: un cálculo, nunca un movimiento.

Disponible = ``stock_actual`` − unidades de pedidos ``reservado``. Se valida con las variantes
bloqueadas: dos operaciones no pueden prometer la misma unidad.

Los ajustes no miran las reservas, porque reflejan lo que hay en el depósito: si el stock queda por
debajo de lo reservado, la respuesta lo advierte (``comprometidas``).
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ConflictoError
from app.models import DetallePedido, Pedido, Variante


def reservado_por_variante(
    session: Session, variante_ids, *, excluir_pedido_id: int | None = None
) -> dict[int, int]:
    ids = set(variante_ids)
    if not ids:
        return {}
    consulta = (
        select(DetallePedido.variante_id, func.sum(DetallePedido.cantidad))
        .join(Pedido, Pedido.id == DetallePedido.pedido_id)
        .where(Pedido.estado == "reservado", DetallePedido.variante_id.in_(ids))
        .group_by(DetallePedido.variante_id)
    )
    if excluir_pedido_id is not None:
        consulta = consulta.where(Pedido.id != excluir_pedido_id)
    return {vid: int(total) for vid, total in session.execute(consulta)}


def comprometidas(session: Session, variante_ids) -> list[dict]:
    """Variantes con menos stock que lo reservado: hay pedidos que no se van a poder entregar.

    Para avisar después de un ajuste, un conteo o una anulación de compra (que no se impiden).
    """
    reservado = reservado_por_variante(session, variante_ids)
    if not reservado:
        return []
    filas = session.execute(
        select(Variante.id, Variante.sku, Variante.stock_actual)
        .where(Variante.id.in_(reservado))
        .order_by(Variante.id)
    )
    return [
        {"variante_id": vid, "sku": sku, "stock": actual, "reservado": reservado[vid]}
        for vid, sku, actual in filas
        if actual < reservado[vid]
    ]


def detalle_con_disponible(
    session: Session, lineas, *, excluir_pedido_id: int | None = None
) -> list[dict]:
    """Líneas cotizadas con el disponible para vender de cada variante (vista previa)."""
    reservado = reservado_por_variante(
        session, {ln.variante.id for ln in lineas}, excluir_pedido_id=excluir_pedido_id
    )
    return [
        {
            **ln.a_dict(),
            "disponible": ln.variante.stock_actual - reservado.get(ln.variante.id, 0),
        }
        for ln in lineas
    ]


def validar_disponible(
    session: Session, lineas, *, excluir_pedido_id: int | None = None, mensaje: str
) -> None:
    """Lanza 409 ``stock_insuficiente`` con el detalle si alguna línea supera el disponible.

    Las variantes de ``lineas`` deben estar bloqueadas por la transacción actual.
    """
    reservado = reservado_por_variante(
        session, {ln.variante.id for ln in lineas}, excluir_pedido_id=excluir_pedido_id
    )
    faltantes = []
    for ln in lineas:
        disponible = ln.variante.stock_actual - reservado.get(ln.variante.id, 0)
        if ln.cantidad > disponible:
            faltantes.append(
                {
                    "indice": ln.indice,
                    "variante_id": ln.variante.id,
                    "sku": ln.variante.sku,
                    "stock": ln.variante.stock_actual,
                    "reservado": reservado.get(ln.variante.id, 0),
                    "disponible": max(disponible, 0),
                    "solicitado": ln.cantidad,
                }
            )
    if faltantes:
        raise ConflictoError(mensaje, code="stock_insuficiente", details={"items": faltantes})

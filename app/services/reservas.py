"""Reservas de stock por pedidos: un CÁLCULO, nunca un movimiento.

Disponible para vender = ``stock_actual`` − unidades de los pedidos en estado ``reservado``.
Las ventas y las nuevas reservas validan contra el disponible con las variantes ya
bloqueadas (``SELECT ... FOR UPDATE``): dos operaciones sobre la misma variante se
ordenan y no pueden prometer la misma unidad dos veces.

Los ajustes, pérdidas y conteos físicos NO miran las reservas (reflejan la realidad del
depósito): si el stock real baja por debajo de lo reservado, el pedido no podrá
convertirse hasta reponer, y el servidor lo informa con el detalle.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ConflictoError
from app.models import DetallePedido, Pedido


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

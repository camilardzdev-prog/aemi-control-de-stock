"""Políticas comerciales de cada negocio, configurables (tabla ``configuracion``).

Por defecto no cambian nada: sin tope de descuento y sin liberar reservas vencidas. El
sistema no decide por el negocio; ofrece el control a quien lo quiera activar.

- ``descuento_maximo_porcentaje``: tope para quien NO tiene ``precios.editar`` (quien fija los
  precios no tiene tope). ``None`` = sin tope. Alcanza a ventas y a pedidos convertidos.
- ``liberar_reservas_vencidas``: ``flask stock liberar-reservas`` devuelve a ``abierto`` los
  pedidos reservados cuyo ``valido_hasta`` ya pasó, para que dejen de retener stock.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ValidacionError
from app.models import Configuracion, Pedido
from app.services import auditoria, informes, stock

CLAVE = "politicas"
POR_DEFECTO = {"descuento_maximo_porcentaje": None, "liberar_reservas_vencidas": False}


def obtener(session: Session) -> dict:
    registro = session.get(Configuracion, CLAVE)
    return {**POR_DEFECTO, **(registro.valor if registro else {})}


def guardar(session: Session, datos: dict, *, actor_id: int) -> dict:
    tope = datos["descuento_maximo_porcentaje"]
    nuevo = {
        "descuento_maximo_porcentaje": None if tope is None else format(tope, "f"),
        "liberar_reservas_vencidas": datos["liberar_reservas_vencidas"],
    }
    registro = session.get(Configuracion, CLAVE, with_for_update=True)
    antes = dict(registro.valor) if registro else None
    if registro is None:
        session.add(Configuracion(clave=CLAVE, valor=nuevo, actualizado_por=actor_id))
    else:
        registro.valor = nuevo
        registro.actualizado_por = actor_id
    auditoria.registrar(
        session,
        "politicas.configurar",
        "configuracion",
        antes=antes,
        despues=nuevo,
        usuario_id=actor_id,
    )
    return nuevo


def validar_descuento(session: Session, descuento: Decimal, subtotal: Decimal) -> None:
    """Lanza 422 si supera el tope configurado (comparación exacta, sin redondear)."""
    tope = obtener(session)["descuento_maximo_porcentaje"]
    if tope is not None and descuento * 100 > subtotal * Decimal(tope):
        visible = format(Decimal(tope).normalize(), "f").replace(".", ",")
        mensaje = f"El descuento máximo permitido es {visible} %."
        raise ValidacionError(
            mensaje,
            details={"campos": {"descuento": [mensaje]}},
            code="descuento_excedido",
        )


def liberar_reservas_vencidas(session: Session) -> dict:
    from app.services import numeracion, pedidos  # diferido: pedidos usa ventas, que usa esto

    if not obtener(session)["liberar_reservas_vencidas"]:
        return {"activo": False, "liberados": []}
    hoy = informes.hoy_local(stock.zona_horaria_negocio(session))
    vencidos = session.scalars(
        select(Pedido)
        .where(Pedido.estado == "reservado", Pedido.valido_hasta < hoy)
        .order_by(Pedido.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for pedido in vencidos:
        pedidos.cambiar_estado(session, pedido, "abierto", "liberar_vencido", None)
    return {
        "activo": True,
        "liberados": [numeracion.formatear("P", p.numero) for p in vencidos],
    }

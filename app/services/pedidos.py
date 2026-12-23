"""Pedidos y presupuestos de venta (mayorista).

Estados: ``abierto`` -> (``reservado`` <-> ``abierto``) -> ``convertido`` | ``cancelado``.

- Un pedido NUNCA genera movimientos de stock. Reservado, sus cantidades se descuentan
  del disponible para vender (services/reservas) hasta convertirlo o cancelarlo.
- Precios cotizados por el servidor (services/precios) y guardados en el pedido. Al
  convertir se respetan si el presupuesto sigue vigente (``valido_hasta``); si venció hay
  que pedir ``recalcular`` y se cotiza con los precios actuales.
- Convertir exige ``total_esperado``: el importe que vio y aceptó quien confirma. Si ya no
  es el vigente, 409 ``total_cambio`` y el pedido queda como estaba.
- Recalcular usa la lista del pedido solo si sigue activa; si se desactivó, la del cliente
  (también activa) o el precio base. Sin recalcular, la venta conserva la lista cotizada.
- Desactivar un producto, variante o presentación impide pedidos y reservas nuevas, pero un
  pedido YA reservado se puede entregar: esas unidades estaban comprometidas (y una variante
  desactivada admite salidas, ver services/stock).
- Convertir crea una venta normal (services/ventas.crear_venta), validando stock en ese
  momento; si falta stock, nada cambia y se informa el detalle (409).
- Cancelar o convertir es definitivo (trigger ``trg_pedidos_bu``). Nunca se borra.
Orden de bloqueos: pedido -> variantes -> cliente -> secuencia.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import (
    Cliente,
    DetallePedido,
    ListaPrecios,
    Pedido,
    Presentacion,
    Producto,
    Usuario,
    Variante,
)
from app.services import auditoria, clientes, numeracion, precios, reservas, stock, ventas
from app.services.filtros import Periodo
from app.services.idempotencia import Operacion
from app.tiempo import ahora_utc


def _hoy_local(session: Session) -> date:
    from app.services import informes

    return informes.hoy_local(stock.zona_horaria_negocio(session))


def bloquear(session: Session, pedido_id: int) -> Pedido:
    pedido = session.execute(
        select(Pedido)
        .where(Pedido.id == pedido_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if pedido is None:
        raise NoEncontradoError("El pedido no existe.")
    return pedido


def _abierto_o_error(pedido: Pedido) -> None:
    if pedido.estado in ("convertido", "cancelado"):
        raise ConflictoError(
            f"El pedido ya está {pedido.estado}: no se puede modificar.", code="pedido_cerrado"
        )


def crear(
    session: Session,
    datos: dict,
    *,
    usuario_id: int,
    clave: str,
    hash_payload: str,
    puede_elegir_lista: bool,
) -> Pedido:
    valido_hasta = datos.get("valido_hasta")
    if valido_hasta is not None and valido_hasta < _hoy_local(session):
        raise ValidacionError(
            details={"campos": {"valido_hasta": ["No puede ser una fecha pasada."]}}
        )
    items = datos["items"]
    variantes = stock.bloquear_variantes(session, [i["variante_id"] for i in items])
    lineas = precios.lineas_desde_items(session, items, variantes)
    cliente = clientes.activo_o_error(session, datos.get("cliente_id"))
    lista = precios.resolver_lista(
        session, lista_id=datos.get("lista_id"), cliente=cliente, puede_elegir=puede_elegir_lista
    )
    subtotal = precios.cotizar(session, lineas, lista=lista)
    precios.exigir_total(
        datos.get("total_esperado"),
        subtotal,
        "Los precios cambiaron: el pedido no se guardó. Revisá el importe y confirmá de nuevo.",
    )
    reservar = bool(datos.get("reservar"))
    if reservar:
        reservas.validar_disponible(
            session, lineas, mensaje="Stock insuficiente para reservar: el pedido no se creó."
        )

    pedido = Pedido(
        numero=numeracion.siguiente_numero(session, "pedido"),
        cliente_id=cliente.id if cliente else None,
        lista_id=lista.id if lista else None,
        usuario_id=usuario_id,
        fecha=ahora_utc(),
        valido_hasta=valido_hasta,
        estado="reservado" if reservar else "abierto",
        subtotal=subtotal,
        notas=datos.get("notas") or None,
        clave_idempotencia=clave,
        hash_payload=hash_payload,
    )
    session.add(pedido)
    session.flush()
    for ln in lineas:
        session.add(
            DetallePedido(
                pedido_id=pedido.id,
                variante_id=ln.variante.id,
                presentacion_id=ln.presentacion.id if ln.presentacion else None,
                cantidad_presentacion=ln.cantidad_presentacion,
                factor=ln.factor,
                cantidad=ln.cantidad,
                precio_unitario=ln.precio_unitario,
                subtotal=ln.subtotal,
            )
        )
    session.flush()
    auditoria.registrar(
        session,
        "pedido.crear",
        "pedido",
        pedido.id,
        despues={
            "numero": pedido.numero,
            "estado": pedido.estado,
            "cliente_id": pedido.cliente_id,
            "lista_id": pedido.lista_id,
            "subtotal": subtotal,
            "items": len(lineas),
        },
        usuario_id=usuario_id,
    )
    return pedido


def _detalles(session: Session, pedido_id: int) -> list[DetallePedido]:
    return session.scalars(
        select(DetallePedido).where(DetallePedido.pedido_id == pedido_id).order_by(DetallePedido.id)
    ).all()


def _items_de(detalles: list[DetallePedido]) -> list[dict]:
    return [
        (
            {
                "variante_id": d.variante_id,
                "presentacion_id": d.presentacion_id,
                "cantidad_presentacion": d.cantidad_presentacion,
            }
            if d.presentacion_id
            else {"variante_id": d.variante_id, "cantidad": d.cantidad}
        )
        for d in detalles
    ]


def cambiar_estado(
    session: Session, pedido: Pedido, nuevo: str, accion: str, usuario_id: int | None
):
    antes = pedido.estado
    pedido.estado = nuevo
    session.flush()
    auditoria.registrar(
        session, f"pedido.{accion}", "pedido", pedido.id, antes={"estado": antes},
        despues={"estado": nuevo}, usuario_id=usuario_id,
    )  # fmt: skip


def reservar(session: Session, pedido_id: int, *, usuario_id: int) -> Pedido:
    pedido = bloquear(session, pedido_id)
    _abierto_o_error(pedido)
    if pedido.estado == "reservado":
        return pedido
    detalles = _detalles(session, pedido.id)
    variantes = stock.bloquear_variantes(session, [d.variante_id for d in detalles])
    lineas = precios.lineas_desde_items(session, _items_de(detalles), variantes)
    reservas.validar_disponible(
        session, lineas, mensaje="Stock insuficiente para reservar este pedido."
    )
    cambiar_estado(session, pedido, "reservado", "reservar", usuario_id)
    return pedido


def liberar(session: Session, pedido_id: int, *, usuario_id: int) -> Pedido:
    pedido = bloquear(session, pedido_id)
    _abierto_o_error(pedido)
    if pedido.estado == "reservado":
        cambiar_estado(session, pedido, "abierto", "liberar", usuario_id)
    return pedido


def cancelar(session: Session, pedido_id: int, motivo: str, *, usuario_id: int) -> Pedido:
    pedido = bloquear(session, pedido_id)
    _abierto_o_error(pedido)
    antes = pedido.estado
    pedido.estado = "cancelado"
    pedido.cancelado_por = usuario_id
    pedido.cancelado_en = ahora_utc()
    pedido.motivo_cancelacion = motivo
    session.flush()
    auditoria.registrar(
        session, "pedido.cancelar", "pedido", pedido.id, antes={"estado": antes},
        despues={"estado": "cancelado", "motivo": motivo}, usuario_id=usuario_id,
    )  # fmt: skip
    return pedido


def _lista_para_convertir(
    session: Session, pedido: Pedido, *, recalcular: bool
) -> ListaPrecios | None:
    lista = session.get(ListaPrecios, pedido.lista_id) if pedido.lista_id else None
    if not recalcular or (lista is not None and lista.activo):
        return lista
    cliente = session.get(Cliente, pedido.cliente_id) if pedido.cliente_id else None
    return precios.resolver_lista(session, lista_id=None, cliente=cliente, puede_elegir=False)


def cotizar_actual(session: Session, pedido: Pedido) -> dict:
    """Importe del pedido con los precios de HOY (lo que cobraría ``recalcular``). No guarda."""
    _abierto_o_error(pedido)
    detalles = _detalles(session, pedido.id)
    variantes = {
        v.id: v
        for v in session.scalars(
            select(Variante).where(Variante.id.in_({d.variante_id for d in detalles}))
        )
    }
    lineas = precios.lineas_desde_items(
        session,
        _items_de(detalles),
        variantes,
        permitir_inactivos=pedido.estado == "reservado",
    )
    lista = _lista_para_convertir(session, pedido, recalcular=True)
    subtotal = precios.cotizar(session, lineas, lista=lista)
    return {
        "lista": {"id": lista.id, "nombre": lista.nombre} if lista else None,
        "items": reservas.detalle_con_disponible(session, lineas, excluir_pedido_id=pedido.id),
        "subtotal": subtotal,
        "subtotal_presupuesto": pedido.subtotal,
        "vencido": _vencido(session, pedido),
    }


def _vencido(session: Session, pedido: Pedido) -> bool:
    return bool(pedido.valido_hasta and pedido.valido_hasta < _hoy_local(session))


def convertir(
    session: Session,
    pedido_id: int,
    datos: dict,
    *,
    usuario_id: int,
    clave: str,
    hash_payload: str,
    puede_credito: bool,
    sin_tope_descuento: bool = False,
):
    pedido = bloquear(session, pedido_id)
    _abierto_o_error(pedido)
    recalcular = bool(datos.get("recalcular"))
    if not recalcular and _vencido(session, pedido):
        raise ConflictoError(
            "El presupuesto venció: confirmá con los precios actuales (recalcular).",
            code="presupuesto_vencido",
            details={"valido_hasta": pedido.valido_hasta},
        )
    detalles = _detalles(session, pedido.id)
    venta = ventas.crear_venta(
        session,
        {
            "items": _items_de(detalles),
            "metodo_pago": datos["metodo_pago"],
            "descuento": datos.get("descuento"),
            "total_esperado": datos["total_esperado"],
            "cliente_id": pedido.cliente_id,
        },
        Operacion(usuario_id, clave, hash_payload),
        ventas.Autorizacion(
            vender_a_credito=puede_credito, superar_tope_descuento=sin_tope_descuento
        ),
        ventas.PedidoConvertido(
            id=pedido.id,
            lista=_lista_para_convertir(session, pedido, recalcular=recalcular),
            precios_fijos=(
                None if recalcular else {d.variante_id: d.precio_unitario for d in detalles}
            ),
            permitir_inactivos=pedido.estado == "reservado",
        ),
    )
    antes = pedido.estado
    pedido.estado = "convertido"
    pedido.venta_id = venta.id
    session.flush()
    auditoria.registrar(
        session, "pedido.convertir", "pedido", pedido.id, antes={"estado": antes},
        despues={
            "estado": "convertido",
            "venta_id": venta.id,
            "recalculado": recalcular,
            "subtotal_presupuesto": pedido.subtotal,
            "lista_presupuesto_id": pedido.lista_id,
            "total": venta.total,
            "lista_id": venta.lista_id,
        },
        usuario_id=usuario_id,
    )  # fmt: skip
    return pedido, venta


# ------------------------------------------------------------------ consulta
def consulta(*, estado: str | None, cliente_id: int | None, periodo: Periodo) -> Select[Any]:
    pedidos = select(Pedido)
    if estado:
        pedidos = pedidos.where(Pedido.estado == estado)
    if cliente_id:
        pedidos = pedidos.where(Pedido.cliente_id == cliente_id)
    return periodo.filtrar(pedidos, Pedido.fecha).order_by(Pedido.numero.desc())


def contar_abiertos(session: Session, cliente_id: int) -> int:
    return session.scalar(
        select(func.count())
        .select_from(Pedido)
        .where(Pedido.cliente_id == cliente_id, Pedido.estado.in_(("abierto", "reservado")))
    )


def serializar_lista(session: Session, pagina: list[Pedido]) -> list[dict]:
    """Una página de pedidos: clientes, listas y usuarios se traen juntos, no de a uno."""
    # ``session.get`` los encuentra ya cargados mientras esta lista los mantenga vivos.
    _cargados = [
        session.scalars(select(modelo).where(modelo.id.in_(ids - {None}))).all()
        for modelo, ids in (
            (Cliente, {p.cliente_id for p in pagina}),
            (ListaPrecios, {p.lista_id for p in pagina}),
            (Usuario, {p.usuario_id for p in pagina}),
        )
        if ids - {None}
    ]
    hoy = _hoy_local(session)
    return [
        {
            **serializar(session, p, con_items=False),
            "vencido": bool(p.valido_hasta and p.valido_hasta < hoy),
        }
        for p in pagina
    ]


def serializar(session: Session, pedido: Pedido, *, con_items: bool = True) -> dict:
    cliente = session.get(Cliente, pedido.cliente_id) if pedido.cliente_id else None
    lista = session.get(ListaPrecios, pedido.lista_id) if pedido.lista_id else None
    usuario = session.get(Usuario, pedido.usuario_id)
    datos = {
        "id": pedido.id,
        "numero": pedido.numero,
        "comprobante": numeracion.formatear("P", pedido.numero),
        "fecha": pedido.fecha,
        "valido_hasta": pedido.valido_hasta,
        "estado": pedido.estado,
        "cliente": {"id": cliente.id, "nombre": cliente.nombre} if cliente else None,
        "lista": {"id": lista.id, "nombre": lista.nombre} if lista else None,
        "usuario": {"id": usuario.id, "nombre": usuario.nombre},
        "subtotal": pedido.subtotal,
        "notas": pedido.notas,
        "venta_id": pedido.venta_id,
        "cancelacion": (
            {"en": pedido.cancelado_en, "motivo": pedido.motivo_cancelacion}
            if pedido.estado == "cancelado"
            else None
        ),
    }
    if con_items:
        filas = session.execute(
            select(
                DetallePedido,
                Variante.sku,
                Variante.stock_actual,
                Producto.nombre,
                Presentacion.nombre,
                and_(
                    Variante.activo,
                    Producto.activo,
                    func.coalesce(Presentacion.activo, True),
                ),
            )
            .join(Variante, Variante.id == DetallePedido.variante_id)
            .join(Producto, Producto.id == Variante.producto_id)
            .outerjoin(Presentacion, Presentacion.id == DetallePedido.presentacion_id)
            .where(DetallePedido.pedido_id == pedido.id)
            .order_by(DetallePedido.id)
        ).all()
        datos["items"] = [
            {
                "variante_id": d.variante_id,
                "sku": sku,
                "producto": producto,
                "presentacion": (
                    {
                        "id": d.presentacion_id,
                        "nombre": presentacion,
                        "factor": d.factor,
                        "cantidad": d.cantidad_presentacion,
                    }
                    if d.presentacion_id
                    else None
                ),  # fmt: skip
                "cantidad": d.cantidad,
                "precio_unitario": d.precio_unitario,
                "subtotal": d.subtotal,
                "stock_actual": stock_actual,
                "activo": bool(activo),
            }
            for d, sku, stock_actual, producto, presentacion, activo in filas
        ]
        datos["vencido"] = _vencido(session, pedido)
    return datos

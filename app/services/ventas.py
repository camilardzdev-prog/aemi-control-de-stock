"""Ventas y anulaciones.

- Precios y totales los calcula el servidor con los precios vigentes de cada variante.
- No se vende más de lo disponible (validación previa + CHECK/trigger en la base).
- Una venta descuenta stock con movimientos ``salida_venta`` que referencian a la venta.
- Anular nunca borra: genera movimientos ``anulacion_venta`` (compensatorios) y cambia el
  estado a ``anulada`` (el trigger de la base solo permite esa transición, una vez).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NotRequired, TypedDict

from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ConflictoError, NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.models import (
    Cliente,
    DetalleVenta,
    ListaPrecios,
    Presentacion,
    Producto,
    Usuario,
    Variante,
    Venta,
)
from app.services import auditoria, clientes, numeracion, politicas, precios, reservas, stock
from app.services.filtros import Periodo, patron_like
from app.services.idempotencia import Operacion
from app.tiempo import ahora_utc

CERO = Decimal("0.00")


class ItemVenta(TypedDict):
    """``cantidad`` en unidades, o la presentación y cuántas se llevan."""

    variante_id: int
    cantidad: NotRequired[int]
    presentacion_id: NotRequired[int]
    cantidad_presentacion: NotRequired[int]


class VentaNueva(TypedDict):
    items: list[ItemVenta]
    metodo_pago: str
    descuento: NotRequired[Decimal | None]
    total_esperado: NotRequired[Decimal | None]
    cliente_id: NotRequired[int | None]
    cliente_nombre: NotRequired[str | None]
    lista_id: NotRequired[int | None]


@dataclass(frozen=True)
class Autorizacion:
    """Lo que puede hacer en una venta quien la registra."""

    elegir_lista: bool = False
    vender_a_credito: bool = False
    superar_tope_descuento: bool = False


@dataclass(frozen=True)
class PedidoConvertido:
    """Condiciones que una venta hereda del pedido que le dio origen.

    La reserva del propio pedido no cuenta contra el disponible, y lo ya reservado se entrega
    aunque después se haya desactivado (``permitir_inactivos``). Con ``precios_fijos`` se guarda
    ``lista`` tal cual, aunque sea None: es la lista con la que se cotizó, no la que el cliente
    tenga hoy.
    """

    id: int
    lista: ListaPrecios | None
    precios_fijos: dict[int, Decimal] | None
    permitir_inactivos: bool


def _cliente_activo(session: Session, cliente_id: int | None) -> Cliente | None:
    if cliente_id is None:
        return None
    cliente = clientes.bloquear(session, cliente_id)
    if not cliente.activo:
        raise ValidacionError(details={"campos": {"cliente_id": ["El cliente está desactivado."]}})
    return cliente


def _descuento_valido(
    session: Session, descuento: Decimal | None, subtotal: Decimal, *, sin_tope: bool
) -> Decimal:
    descuento = descuento or CERO
    if descuento > subtotal:
        raise ValidacionError(details={"campos": {"descuento": ["No puede superar el subtotal."]}})
    if descuento and not sin_tope:
        politicas.validar_descuento(session, descuento, subtotal)
    return descuento


def _guardar_items(session: Session, venta: Venta, lineas: list[precios.Linea]) -> None:
    """Detalle de la venta y salida de stock, con las variantes ya bloqueadas."""
    for linea in lineas:
        session.add(
            DetalleVenta(
                venta_id=venta.id,
                variante_id=linea.variante.id,
                cantidad=linea.cantidad,
                precio_unitario=linea.precio_unitario,
                costo_unitario=linea.variante.precio_compra,  # costo al momento de la venta
                subtotal=linea.subtotal,
                presentacion_id=linea.presentacion.id if linea.presentacion else None,
                cantidad_presentacion=linea.cantidad_presentacion,
                factor=linea.factor,
            )
        )
    session.flush()
    for linea in sorted(lineas, key=lambda ln: ln.variante.id):
        stock.registrar_movimiento(
            session,
            variante_id=linea.variante.id,
            tipo="salida_venta",
            cantidad=linea.cantidad,
            motivo=f"Venta {numeracion.formatear('V', venta.numero)}",
            usuario_id=venta.usuario_id,
            clave_idempotencia=f"venta:{venta.id}:{linea.variante.id}",
            referencia_tipo="venta",
            referencia_id=venta.id,
        )


def _lista_aplicable(
    session: Session,
    datos: VentaNueva,
    cliente: Cliente | None,
    autorizacion: Autorizacion,
    pedido: PedidoConvertido | None,
) -> ListaPrecios | None:
    if pedido and (pedido.lista is not None or pedido.precios_fijos is not None):
        return pedido.lista
    return precios.resolver_lista(
        session,
        lista_id=datos.get("lista_id"),
        cliente=cliente,
        puede_elegir=autorizacion.elegir_lista,
    )


def crear_venta(
    session: Session,
    datos: VentaNueva,
    operacion: Operacion,
    autorizacion: Autorizacion,
    pedido: PedidoConvertido | None = None,
) -> Venta:
    """Registra una venta, directa o al convertir un ``pedido``.

    Orden de bloqueos fijo: variantes -> cliente -> secuencia (ver services/numeracion).
    """
    items = datos["items"]
    variantes = stock.bloquear_variantes(session, [i["variante_id"] for i in items])
    lineas = precios.lineas_desde_items(
        session, items, variantes, permitir_inactivos=bool(pedido and pedido.permitir_inactivos)
    )
    cliente = _cliente_activo(session, datos.get("cliente_id"))
    lista = _lista_aplicable(session, datos, cliente, autorizacion, pedido)
    reservas.validar_disponible(
        session,
        lineas,
        excluir_pedido_id=pedido.id if pedido else None,
        mensaje="Stock insuficiente: no se registró la venta.",
    )

    subtotal = precios.cotizar(
        session, lineas, lista=lista, precios_fijos=pedido.precios_fijos if pedido else None
    )
    descuento = _descuento_valido(
        session, datos.get("descuento"), subtotal, sin_tope=autorizacion.superar_tope_descuento
    )
    total = subtotal - descuento
    precios.exigir_total(
        datos.get("total_esperado"),
        total,
        "El total cambió (se actualizaron precios). Revisá la venta y confirmá de nuevo.",
    )
    if datos["metodo_pago"] == "cuenta_corriente":
        _validar_cuenta_corriente(
            session, cliente, total, puede_credito=autorizacion.vender_a_credito
        )

    venta = Venta(
        numero=numeracion.siguiente_numero(session, "venta"),
        usuario_id=operacion.usuario_id,
        fecha=ahora_utc(),
        cliente_nombre=datos.get("cliente_nombre") or (cliente.nombre if cliente else None),
        cliente_id=cliente.id if cliente else None,
        lista_id=lista.id if lista else None,
        subtotal=subtotal,
        descuento=descuento,
        total=total,
        metodo_pago=datos["metodo_pago"],
        clave_idempotencia=operacion.clave,
        hash_payload=operacion.hash_payload,
    )
    session.add(venta)
    session.flush()
    _guardar_items(session, venta, lineas)
    auditoria.registrar(
        session,
        "venta.crear",
        "venta",
        venta.id,
        despues={
            "numero": venta.numero,
            "total": total,
            "descuento": descuento,
            "items": len(items),
            "cliente_id": venta.cliente_id,
            "lista_id": venta.lista_id,
            "metodo_pago": venta.metodo_pago,
        },
        usuario_id=operacion.usuario_id,
    )
    return venta


def _validar_cuenta_corriente(
    session: Session, cliente: Cliente | None, total: Decimal, *, puede_credito: bool
) -> None:
    if not puede_credito:
        raise PermisoDenegadoError("Vender a cuenta corriente requiere el permiso ventas.credito.")
    if cliente is None:
        raise ValidacionError(
            details={"campos": {"cliente_id": ["Para vender a cuenta corriente elegí el cliente."]}}
        )
    if cliente.condicion != "cuenta_corriente":
        raise ValidacionError(
            details={
                "campos": {"metodo_pago": ["Este cliente no tiene habilitada la cuenta corriente."]}
            }
        )
    if cliente.limite_credito is not None:
        from app.services import cuentas  # diferido: cuentas importa este módulo

        saldo = cuentas.saldo_cliente(session, cliente.id)
        if saldo + total > cliente.limite_credito:
            raise ConflictoError(
                "La venta supera el límite de crédito del cliente.",
                code="limite_credito_excedido",
                details={
                    "limite": cliente.limite_credito,
                    "saldo_actual": saldo,
                    "total_venta": total,
                    "disponible": max(cliente.limite_credito - saldo, CERO),
                },
            )


def anular_venta(session: Session, venta_id: int, motivo: str, *, usuario_id: int) -> Venta:
    """Bloquea en el mismo orden que ventas y cobros: variantes -> cliente -> venta.

    Con la venta primero, una venta, un cobro y una anulación simultáneos del mismo cliente
    formaban un ciclo (deadlock). Los ítems y el cliente de una venta no cambian: se pueden
    leer antes de bloquear; el estado se lee ya con todo bloqueado.
    """
    detalles = session.scalars(
        select(DetalleVenta)
        .where(DetalleVenta.venta_id == venta_id)
        .order_by(DetalleVenta.variante_id)
    ).all()
    stock.bloquear_variantes(session, [d.variante_id for d in detalles])
    cliente_id = session.scalar(
        select(Venta.cliente_id).where(
            Venta.id == venta_id, Venta.metodo_pago == "cuenta_corriente"
        )
    )
    if cliente_id is not None:
        clientes.bloquear(session, cliente_id)
    venta = session.execute(
        select(Venta)
        .where(Venta.id == venta_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if venta is None:
        raise NoEncontradoError("La venta no existe.")
    if venta.estado == "anulada":
        raise ConflictoError("La venta ya está anulada.", code="venta_ya_anulada")
    if venta.metodo_pago == "cuenta_corriente":
        from app.services import cuentas  # diferido: cuentas importa este módulo

        if cuentas.imputado_por_venta(session, [venta.id]).get(venta.id):
            raise ConflictoError(
                "La venta tiene cobros imputados: anulá primero esos cobros.",
                code="venta_con_cobros",
            )

    for detalle in detalles:
        stock.registrar_movimiento(
            session,
            variante_id=detalle.variante_id,
            tipo="anulacion_venta",
            cantidad=detalle.cantidad,
            motivo=f"Anulación {numeracion.formatear('V', venta.numero)}: {motivo}",
            usuario_id=usuario_id,
            clave_idempotencia=f"anulacion:{venta.id}:{detalle.variante_id}",
            referencia_tipo="venta",
            referencia_id=venta.id,
        )
    venta.estado = "anulada"
    venta.anulada_por = usuario_id
    venta.anulada_en = ahora_utc()
    venta.motivo_anulacion = motivo
    session.flush()
    auditoria.registrar(
        session,
        "venta.anular",
        "venta",
        venta.id,
        antes={"estado": "confirmada"},
        despues={"estado": "anulada", "motivo": motivo, "numero": venta.numero},
        usuario_id=usuario_id,
    )
    return venta


# ------------------------------------------------------------------ consultas
ORDEN = {"fecha": Venta.fecha, "numero": Venta.numero, "total": Venta.total}


@dataclass(frozen=True)
class Filtros:
    estado: str | None = None
    metodo_pago: str | None = None
    usuario_id: int | None = None
    numero: int | None = None
    cliente_id: int | None = None
    cliente_nombre: str = ""
    periodo: Periodo = Periodo()


def consulta(filtros: Filtros, *, orden: list[ColumnElement[Any]]) -> Select[Venta, str]:
    """Ventas con el nombre de quien las registró."""
    ventas = select(Venta, Usuario.nombre).join(Usuario, Usuario.id == Venta.usuario_id)
    for columna, valor in (
        (Venta.estado, filtros.estado),
        (Venta.metodo_pago, filtros.metodo_pago),
        (Venta.usuario_id, filtros.usuario_id),
        (Venta.numero, filtros.numero),
        (Venta.cliente_id, filtros.cliente_id),
    ):
        if valor is not None:
            ventas = ventas.where(columna == valor)
    if filtros.cliente_nombre:
        patron = patron_like(filtros.cliente_nombre)
        ventas = ventas.where(Venta.cliente_nombre.like(patron, escape="\\"))
    return filtros.periodo.filtrar(ventas, Venta.fecha).order_by(*orden, Venta.id.desc())


# ------------------------------------------------------------------ serialización
def _cliente_resumen(session: Session, cliente_id: int | None) -> dict | None:
    if cliente_id is None:
        return None
    cliente = session.get_one(Cliente, cliente_id)
    return {"id": cliente.id, "nombre": cliente.nombre}


def _lista_resumen(session: Session, lista_id: int | None) -> dict | None:
    if lista_id is None:
        return None
    lista = session.get_one(ListaPrecios, lista_id)
    return {"id": lista.id, "nombre": lista.nombre}


def _items(session: Session, venta_id: int, *, ver_costos: bool) -> list[dict]:
    filas = session.execute(
        select(DetalleVenta, Variante, Producto.nombre, Presentacion.nombre)
        .join(Variante, Variante.id == DetalleVenta.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Presentacion, Presentacion.id == DetalleVenta.presentacion_id)
        .where(DetalleVenta.venta_id == venta_id)
        .order_by(DetalleVenta.id)
    ).all()
    items = []
    for detalle, variante, producto_nombre, presentacion_nombre in filas:
        item = {
            "variante_id": variante.id,
            "sku": variante.sku,
            "producto": producto_nombre,
            "atributos": variante.atributos or {},
            "presentacion": (
                {
                    "id": detalle.presentacion_id,
                    "nombre": presentacion_nombre,
                    "factor": detalle.factor,
                    "cantidad": detalle.cantidad_presentacion,
                }
                if detalle.presentacion_id
                else None
            ),
            "cantidad": detalle.cantidad,
            "precio_unitario": detalle.precio_unitario,
            "subtotal": detalle.subtotal,
        }
        if ver_costos:
            item["costo_unitario"] = detalle.costo_unitario
        items.append(item)
    return items


def serializar(session: Session, venta: Venta, *, ver_costos: bool) -> dict:
    items = _items(session, venta.id, ver_costos=ver_costos)
    nombres = dict(
        session.execute(
            select(Usuario.id, Usuario.nombre).where(
                Usuario.id.in_({venta.usuario_id, venta.anulada_por or venta.usuario_id})
            )
        ).all()
    )
    datos = {
        "id": venta.id,
        "numero": venta.numero,
        "comprobante": numeracion.formatear("V", venta.numero),
        "fecha": venta.fecha,
        "estado": venta.estado,
        "metodo_pago": venta.metodo_pago,
        "cliente_nombre": venta.cliente_nombre,
        "cliente": _cliente_resumen(session, venta.cliente_id),
        "lista": _lista_resumen(session, venta.lista_id),
        "subtotal": venta.subtotal,
        "descuento": venta.descuento,
        "total": venta.total,
        "usuario": {"id": venta.usuario_id, "nombre": nombres.get(venta.usuario_id)},
        "anulacion": (
            {
                "por": {
                    "id": venta.anulada_por,
                    "nombre": nombres.get(venta.anulada_por) if venta.anulada_por else None,
                },
                "en": venta.anulada_en,
                "motivo": venta.motivo_anulacion,
            }
            if venta.estado == "anulada"
            else None
        ),
        "items": items,
    }
    if venta.metodo_pago == "cuenta_corriente" and venta.estado == "confirmada":
        from app.services import cuentas  # diferido: cuentas importa este módulo

        imputado = cuentas.imputado_por_venta(session, [venta.id]).get(venta.id, CERO)
        datos["cobrado"] = precision.dinero(imputado)
        datos["saldo_pendiente"] = precision.dinero(venta.total - imputado)
    if ver_costos:
        costo_total = sum((i["costo_unitario"] * i["cantidad"] for i in items), CERO)
        datos["costo_total"] = precision.dinero(costo_total)
        datos["margen"] = precision.dinero(venta.total - costo_total)
    return datos


def serializar_resumen(venta: Venta, usuario_nombre: str) -> dict:
    return {
        "id": venta.id,
        "numero": venta.numero,
        "comprobante": numeracion.formatear("V", venta.numero),
        "fecha": venta.fecha,
        "estado": venta.estado,
        "metodo_pago": venta.metodo_pago,
        "cliente_nombre": venta.cliente_nombre,
        "cliente_id": venta.cliente_id,
        "total": venta.total,
        "usuario": {"id": venta.usuario_id, "nombre": usuario_nombre},
    }

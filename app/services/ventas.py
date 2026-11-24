"""Ventas y anulaciones.

- Precios y totales los calcula el servidor con los precios vigentes de cada variante.
- No se vende más de lo disponible (validación previa + CHECK/trigger en la base).
- Una venta descuenta stock con movimientos ``salida_venta`` que referencian a la venta.
- Anular nunca borra: genera movimientos ``anulacion_venta`` (compensatorios) y cambia el
  estado a ``anulada`` (el trigger de la base solo permite esa transición, una vez).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import DetalleVenta, Producto, Usuario, Variante, Venta
from app.services import auditoria, numeracion, stock

CERO = Decimal("0.00")


def _ahora() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _validar_vendibles(session: Session, items: list[dict], variantes: dict[int, Variante]) -> None:
    productos = {
        p.id: p
        for p in session.scalars(
            select(Producto).where(Producto.id.in_({v.producto_id for v in variantes.values()}))
        )
    }
    errores: dict[int, dict] = {}
    for i, item in enumerate(items):
        variante = variantes.get(item["variante_id"])
        if variante is None:
            errores[i] = {"variante_id": ["La variante no existe."]}
        elif not variante.activo or not productos[variante.producto_id].activo:
            errores[i] = {"variante_id": ["El producto o la variante están desactivados."]}
    if errores:
        raise ValidacionError(details={"campos": {"items": errores}})


def _validar_stock(items: list[dict], variantes: dict[int, Variante]) -> None:
    faltantes = [
        {
            "indice": i,
            "variante_id": item["variante_id"],
            "sku": variantes[item["variante_id"]].sku,
            "disponible": variantes[item["variante_id"]].stock_actual,
            "solicitado": item["cantidad"],
        }
        for i, item in enumerate(items)
        if variantes[item["variante_id"]].stock_actual < item["cantidad"]
    ]
    if faltantes:
        raise ConflictoError(
            "Stock insuficiente: no se registró la venta.",
            code="stock_insuficiente",
            details={"items": faltantes},
        )


def crear_venta(
    session: Session, datos: dict, *, usuario_id: int, clave: str, hash_payload: str
) -> Venta:
    items = datos["items"]
    variantes = stock.bloquear_variantes(session, [i["variante_id"] for i in items])
    _validar_vendibles(session, items, variantes)
    _validar_stock(items, variantes)

    lineas = []
    subtotal = CERO
    for item in items:
        variante = variantes[item["variante_id"]]
        importe = precision.importe_linea(variante.precio_venta, item["cantidad"])
        subtotal += importe
        lineas.append((item, variante, importe))

    precision.verificar_rango(subtotal, campo="items")
    descuento = datos.get("descuento", CERO)
    if descuento > subtotal:
        raise ValidacionError(details={"campos": {"descuento": ["No puede superar el subtotal."]}})
    total = subtotal - descuento
    esperado = datos.get("total_esperado")
    if esperado is not None and esperado != total:
        raise ConflictoError(
            "El total cambió (se actualizaron precios). Revisá la venta y confirmá de nuevo.",
            code="total_cambio",
            details={"total_esperado": esperado, "total_actual": total},
        )

    venta = Venta(
        numero=numeracion.siguiente_numero(session, "venta"),
        usuario_id=usuario_id,
        fecha=_ahora(),
        cliente_nombre=datos.get("cliente_nombre") or None,
        subtotal=subtotal,
        descuento=descuento,
        total=total,
        metodo_pago=datos["metodo_pago"],
        clave_idempotencia=clave,
        hash_payload=hash_payload,
    )
    session.add(venta)
    session.flush()

    for item, variante, importe in lineas:
        session.add(
            DetalleVenta(
                venta_id=venta.id,
                variante_id=variante.id,
                cantidad=item["cantidad"],
                precio_unitario=variante.precio_venta,
                costo_unitario=variante.precio_compra,  # costo al momento de la venta
                subtotal=importe,
            )
        )
    session.flush()
    for item, variante, _ in sorted(lineas, key=lambda linea: linea[1].id):
        stock.registrar_movimiento(
            session,
            variante_id=variante.id,
            tipo="salida_venta",
            cantidad=item["cantidad"],
            motivo=f"Venta {numeracion.formatear('V', venta.numero)}",
            usuario_id=usuario_id,
            clave_idempotencia=f"venta:{venta.id}:{variante.id}",
            referencia_tipo="venta",
            referencia_id=venta.id,
        )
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
        },
        usuario_id=usuario_id,
    )
    return venta


def anular_venta(session: Session, venta_id: int, motivo: str, *, usuario_id: int) -> Venta:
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

    detalles = session.scalars(
        select(DetalleVenta)
        .where(DetalleVenta.venta_id == venta.id)
        .order_by(DetalleVenta.variante_id)
    ).all()
    stock.bloquear_variantes(session, [d.variante_id for d in detalles])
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
    venta.anulada_en = _ahora()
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


# ------------------------------------------------------------------ serialización
def serializar(session: Session, venta: Venta, *, ver_costos: bool) -> dict:
    filas = session.execute(
        select(DetalleVenta, Variante, Producto.nombre)
        .join(Variante, Variante.id == DetalleVenta.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .where(DetalleVenta.venta_id == venta.id)
        .order_by(DetalleVenta.id)
    ).all()
    nombres = dict(
        session.execute(
            select(Usuario.id, Usuario.nombre).where(
                Usuario.id.in_({venta.usuario_id, venta.anulada_por or venta.usuario_id})
            )
        ).all()
    )
    items = []
    costo_total = CERO
    for detalle, variante, producto_nombre in filas:
        item = {
            "variante_id": variante.id,
            "sku": variante.sku,
            "producto": producto_nombre,
            "atributos": variante.atributos or {},
            "cantidad": detalle.cantidad,
            "precio_unitario": detalle.precio_unitario,
            "subtotal": detalle.subtotal,
        }
        if ver_costos:
            item["costo_unitario"] = detalle.costo_unitario
            costo_total += detalle.costo_unitario * detalle.cantidad
        items.append(item)
    datos = {
        "id": venta.id,
        "numero": venta.numero,
        "comprobante": numeracion.formatear("V", venta.numero),
        "fecha": venta.fecha,
        "estado": venta.estado,
        "metodo_pago": venta.metodo_pago,
        "cliente_nombre": venta.cliente_nombre,
        "subtotal": venta.subtotal,
        "descuento": venta.descuento,
        "total": venta.total,
        "usuario": {"id": venta.usuario_id, "nombre": nombres.get(venta.usuario_id)},
        "anulacion": (
            {
                "por": {"id": venta.anulada_por, "nombre": nombres.get(venta.anulada_por)},
                "en": venta.anulada_en,
                "motivo": venta.motivo_anulacion,
            }
            if venta.estado == "anulada"
            else None
        ),
        "items": items,
    }
    if ver_costos:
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
        "total": venta.total,
        "usuario": {"id": venta.usuario_id, "nombre": usuario_nombre},
    }

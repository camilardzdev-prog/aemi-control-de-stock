"""Armado de los informes que se exportan: título, columnas y filas de cada planilla.

Las consultas de movimientos y ventas llegan ya filtradas desde la API. Las columnas de costos
se incluyen solo con ``ver_costos``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ValidacionError
from app.models import Categoria, DetalleVenta, Producto, Variante
from app.services import importacion, informes, numeracion, stock
from app.services.planillas import Columna

MAX_FILAS = 100_000


class Planilla(NamedTuple):
    titulo: str
    columnas: list[Columna]
    filas: list[dict]


def hora_local(fecha: datetime | None, zona: ZoneInfo) -> str | None:
    if fecha is None:
        return None
    return fecha.replace(tzinfo=UTC).astimezone(zona).strftime("%Y-%m-%d %H:%M")


def _atributos(valor: dict | None) -> str:
    return "; ".join(f"{k}={v}" for k, v in (valor or {}).items())


def _leer(session: Session, consulta: Select) -> list:
    filas = session.execute(consulta).all()
    if len(filas) > MAX_FILAS:
        raise ValidacionError(
            f"El resultado supera {MAX_FILAS} filas: acotá el período o los filtros.",
            code="exportacion_demasiado_grande",
        )
    return filas


def inventario(
    session: Session, *, categoria_id: int | None, incluir_inactivos: bool, ver_costos: bool
) -> Planilla:
    consulta = informes.consulta_inventario(
        categoria_id=categoria_id, incluir_inactivos=incluir_inactivos
    ).order_by(Producto.nombre, Variante.sku)
    filas = [
        informes.serializar_inventario(f, ver_costos=ver_costos) for f in _leer(session, consulta)
    ]
    for f in filas:
        f["atributos"] = _atributos(f["atributos"])
    columnas = [
        Columna("producto", "Producto"),
        Columna("categoria", "Categoría"),
        Columna("sku", "SKU"),
        Columna("atributos", "Atributos"),
        Columna("stock_actual", "Stock"),
        Columna("stock_minimo", "Stock mínimo"),
        Columna("estado", "Estado"),
        Columna("precio_venta", "Precio de venta", dinero=True),
        Columna("valor_venta", "Valor a precio de venta", dinero=True),
    ]
    if ver_costos:
        columnas += [
            Columna("precio_compra", "Precio de compra", dinero=True),
            Columna("valor_costo", "Valor a costo", dinero=True),
        ]
    return Planilla("Inventario", columnas, filas)


def movimientos(session: Session, consulta: Select, *, zona: ZoneInfo) -> Planilla:
    filas = []
    for f in _leer(session, consulta):
        m = stock.serializar_movimiento(f[0], f[1], f[2], f.usuario_nombre)
        filas.append(
            {
                "id": m["id"],
                "fecha": hora_local(f[0].fecha, zona),
                "tipo": m["tipo_etiqueta"],
                "producto": m["producto"]["nombre"],
                "sku": m["variante"]["sku"],
                "cantidad": m["cantidad_con_signo"],
                "stock_anterior": m["stock_anterior"],
                "stock_posterior": m["stock_posterior"],
                "motivo": m["motivo"],
                "usuario": m["usuario"]["nombre"],
                "referencia": f"{m['referencia']['tipo']} #{m['referencia']['id']}"
                if m["referencia"]
                else None,
            }
        )
    columnas = [
        Columna("id", "N.º"),
        Columna("fecha", "Fecha y hora"),
        Columna("tipo", "Tipo"),
        Columna("producto", "Producto"),
        Columna("sku", "SKU"),
        Columna("cantidad", "Cantidad"),
        Columna("stock_anterior", "Stock anterior"),
        Columna("stock_posterior", "Stock posterior"),
        Columna("motivo", "Motivo"),
        Columna("usuario", "Usuario"),
        Columna("referencia", "Referencia"),
    ]
    return Planilla("Movimientos", columnas, filas)


def _costo_por_venta(session: Session, ventas_ids: list[int]) -> dict:
    filas = session.execute(
        select(DetalleVenta.venta_id, func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad))
        .where(DetalleVenta.venta_id.in_(ventas_ids))
        .group_by(DetalleVenta.venta_id)
    )
    return dict(filas.all())


def ventas(session: Session, consulta: Select, *, zona: ZoneInfo, ver_costos: bool) -> Planilla:
    registros = _leer(session, consulta)
    costos = _costo_por_venta(session, [v.id for v, _ in registros]) if ver_costos else {}
    filas = []
    for venta, usuario in registros:
        fila = {
            "comprobante": numeracion.formatear("V", venta.numero),
            "fecha": hora_local(venta.fecha, zona),
            "estado": venta.estado,
            "metodo_pago": venta.metodo_pago,
            "cliente": venta.cliente_nombre,
            "usuario": usuario,
            "subtotal": venta.subtotal,
            "descuento": venta.descuento,
            "total": venta.total,
        }
        if ver_costos:
            costo = precision.dinero(costos.get(venta.id))
            fila["costo"] = costo
            fila["margen"] = (
                precision.dinero(venta.total - costo) if venta.estado == "confirmada" else None
            )
        filas.append(fila)
    columnas = [
        Columna("comprobante", "Comprobante"),
        Columna("fecha", "Fecha y hora"),
        Columna("estado", "Estado"),
        Columna("metodo_pago", "Medio de pago"),
        Columna("cliente", "Cliente"),
        Columna("usuario", "Vendedor"),
        Columna("subtotal", "Subtotal", dinero=True),
        Columna("descuento", "Descuento", dinero=True),
        Columna("total", "Total", dinero=True),
    ]
    if ver_costos:
        columnas += [
            Columna("costo", "Costo", dinero=True),
            Columna("margen", "Margen", dinero=True),
        ]
    return Planilla("Ventas", columnas, filas)


def mas_vendidos(filas: list[dict], *, ver_costos: bool) -> Planilla:
    columnas = [
        Columna("posicion", "Posición"),
        Columna("producto", "Producto"),
        Columna("categoria", "Categoría"),
        Columna("unidades", "Unidades"),
        Columna("importe", "Importe", dinero=True),
        Columna("ventas", "Ventas"),
    ]
    if ver_costos:
        columnas.append(Columna("margen", "Margen", dinero=True))
    return Planilla("Más vendidos", columnas, filas)


def valor_inventario(datos: dict) -> Planilla:
    filas = datos["categorias"] + [{"categoria": "TOTAL", **datos["totales"]}]
    columnas = [
        Columna("categoria", "Categoría"),
        Columna("unidades", "Unidades"),
        Columna("valor_costo", "Valor a costo", dinero=True),
        Columna("valor_venta", "Valor a precio de venta", dinero=True),
        Columna("margen_potencial", "Margen potencial", dinero=True),
    ]
    return Planilla("Valor del inventario", columnas, filas)


def productos(session: Session, *, incluir_inactivos: bool, ver_costos: bool) -> Planilla:
    """Catálogo con las columnas de la plantilla: se puede volver a importar sin editarlo."""
    consulta = (
        select(Variante, Producto, Categoria.nombre)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .order_by(Producto.nombre, Variante.sku)
    )
    if not incluir_inactivos:
        consulta = consulta.where(Producto.activo.is_(True), Variante.activo.is_(True))
    filas = [
        {
            "nombre": p.nombre,
            "sku": v.sku,
            "precio_compra": v.precio_compra if ver_costos else None,
            "precio_venta": v.precio_venta,
            "descripcion": p.descripcion,
            "categoria": c,
            "codigo_barras": v.codigo_barras,
            "atributos": importacion.texto_atributos(v.atributos),
            "stock_minimo": v.stock_minimo,
            "stock_actual": v.stock_actual,
        }
        for v, p, c in _leer(session, consulta)
    ]
    columnas = [
        Columna("nombre", "nombre"),
        Columna("sku", "sku"),
        Columna("precio_venta", "precio_venta", dinero=True),
        Columna("descripcion", "descripcion"),
        Columna("categoria", "categoria"),
        Columna("codigo_barras", "codigo_barras"),
        Columna("atributos", "atributos"),
        Columna("stock_minimo", "stock_minimo"),
        Columna("stock_actual", "stock_actual"),
    ]
    if ver_costos:
        columnas.insert(2, Columna("precio_compra", "precio_compra", dinero=True))
    return Planilla("Productos", columnas, filas)

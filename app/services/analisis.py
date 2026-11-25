"""Análisis de ventas, rentabilidad, participación, rotación e inventario (panel BI interno).

- Fechas en la zona horaria del negocio; solo ventas CONFIRMADAS (las anuladas no cuentan).
- Importes con Decimal exacto (``app.precision``); el navegador solo los dibuja.
- Costos, márgenes y valor del inventario a costo: SOLO con ``ver_costos=True``. Sin ese
  permiso las claves ni siquiera aparecen en la respuesta.
- Reutiliza ``services/informes`` (misma fuente que los informes y exportaciones).
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app import precision
from app.models import Categoria, DetalleVenta, Producto, Variante, Venta
from app.services import informes, stock

CERO = Decimal("0.00")
AGRUPACIONES = ("dia", "semana", "mes")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _clave(dia: date, agrupar: str) -> tuple[str, str]:
    if agrupar == "semana":
        lunes = dia - timedelta(days=dia.weekday())
        return lunes.isoformat(), f"Sem. {lunes:%d/%m}"
    if agrupar == "mes":
        return dia.strftime("%Y-%m"), f"{MESES[dia.month - 1]} {dia:%Y}"
    return dia.isoformat(), f"{dia:%d/%m}"


def serie(session: Session, desde: date, hasta: date, agrupar: str, *, ver_costos: bool) -> dict:
    zona = stock.zona_horaria_negocio(session)
    diario = informes.resumen_ventas(
        session, desde=desde, hasta=hasta, zona=zona, agrupar="dia", ver_costos=ver_costos
    )
    grupos: OrderedDict[str, dict] = OrderedDict()
    for punto in diario["serie"]:  # un punto por día, incluidos los días sin ventas
        clave, etiqueta = _clave(date.fromisoformat(punto["grupo"]), agrupar)
        g = grupos.setdefault(
            clave,
            {"grupo": clave, "etiqueta": etiqueta, "importe": CERO, "ventas": 0, "unidades": 0}
            | ({"costo": CERO, "margen": CERO} if ver_costos else {}),
        )
        g["importe"] += punto["importe_total"]
        g["ventas"] += punto["cantidad_ventas"]
        g["unidades"] += punto["unidades"]
        if ver_costos:
            g["costo"] += punto["costo_total"]
            g["margen"] += punto["margen"]
    puntos = list(grupos.values())
    for g in puntos:
        for k in ("importe", "costo", "margen"):
            if k in g:
                g[k] = precision.dinero(g[k])
    return {"desde": desde, "hasta": hasta, "puntos": puntos, "totales": diario["totales"]}


def _variacion(actual: Decimal | int, anterior: Decimal | int) -> Decimal | None:
    return informes.variacion_porcentual(actual, anterior)


def comparativa(
    session: Session, desde: date, hasta: date, agrupar: str, *, ver_costos: bool
) -> dict:
    """Período pedido y el inmediatamente anterior de igual duración."""
    largo = (hasta - desde).days
    anterior_hasta = desde - timedelta(days=1)
    anterior_desde = anterior_hasta - timedelta(days=largo)
    actual = serie(session, desde, hasta, agrupar, ver_costos=ver_costos)
    previo = serie(session, anterior_desde, anterior_hasta, agrupar, ver_costos=ver_costos)
    ta, tp = actual["totales"], previo["totales"]
    variaciones = {
        "importe_pct": _variacion(ta["importe_total"], tp["importe_total"]),
        "ventas_pct": _variacion(ta["cantidad_ventas"], tp["cantidad_ventas"]),
        "ticket_pct": _variacion(ta["ticket_promedio"], tp["ticket_promedio"]),
    }
    if ver_costos:
        variaciones["margen_pct"] = _variacion(ta["margen"], tp["margen"])
        for t in (ta, tp):
            t["margen_porcentaje"] = precision.porcentaje(t["margen"], t["importe_total"])
    return {
        "agrupado_por": agrupar,
        "actual": actual,
        "anterior": previo,
        "variaciones": variaciones,
    }


def participacion(session: Session, desde: date, hasta: date, *, ver_costos: bool) -> dict:
    zona = stock.zona_horaria_negocio(session)
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    importe = func.sum(DetalleVenta.subtotal)
    costo = func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad)
    filas = session.execute(
        select(
            Categoria.id,
            func.coalesce(Categoria.nombre, "Sin categoría"),
            importe,
            func.sum(DetalleVenta.cantidad),
            costo,
        )
        .select_from(DetalleVenta)
        .join(Venta, Venta.id == DetalleVenta.venta_id)
        .join(Variante, Variante.id == DetalleVenta.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .where(Venta.estado == "confirmada", Venta.fecha >= inicio, Venta.fecha < fin)
        .group_by(Categoria.id, Categoria.nombre)
        .order_by(importe.desc())
    ).all()
    total = precision.sumar(f[2] for f in filas)
    categorias = []
    for cat_id, nombre, imp, unidades, cst in filas:
        item = {
            "categoria_id": cat_id,
            "categoria": nombre,
            "importe": precision.dinero(imp),
            "unidades": int(unidades),
            "porcentaje": precision.porcentaje(imp, total),
        }
        if ver_costos:
            item["margen"] = precision.dinero(imp - cst)
        categorias.append(item)
    pagos = informes.resumen_ventas(
        session, desde=desde, hasta=hasta, zona=zona, agrupar="metodo_pago"
    )
    total_pagos = pagos["totales"]["importe_total"]
    medios = sorted(
        (
            {
                "metodo_pago": g["grupo"],
                "importe": g["importe_total"],
                "ventas": g["cantidad_ventas"],
                "porcentaje": precision.porcentaje(g["importe_total"], total_pagos),
            }
            for g in pagos["serie"]
        ),
        key=lambda m: m["importe"],
        reverse=True,
    )
    return {
        "desde": desde,
        "hasta": hasta,
        # Por categoría: importe de las líneas, antes del descuento de cada venta.
        "por_categoria": categorias,
        # Por medio de pago: total cobrado de cada venta (después de descuentos).
        "por_medio_pago": medios,
    }


def baja_rotacion(session: Session, *, dias: int, limite: int, ver_costos: bool) -> dict:
    """Variantes activas CON stock que no se vendieron en los últimos ``dias`` días."""
    zona = stock.zona_horaria_negocio(session)
    hoy = informes.hoy_local(zona)
    corte, _ = stock.rango_utc(hoy - timedelta(days=dias - 1), hoy, zona)
    ultima = (
        select(DetalleVenta.variante_id, func.max(Venta.fecha).label("ultima"))
        .join(Venta, Venta.id == DetalleVenta.venta_id)
        .where(Venta.estado == "confirmada")
        .group_by(DetalleVenta.variante_id)
        .subquery()
    )
    consulta = (
        select(Variante, Producto.nombre, ultima.c.ultima)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(ultima, ultima.c.variante_id == Variante.id)
        .where(
            Variante.activo.is_(True),
            Producto.activo.is_(True),
            Variante.stock_actual > 0,
            (ultima.c.ultima.is_(None)) | (ultima.c.ultima < corte),
        )
        .order_by(ultima.c.ultima.is_(None).desc(), ultima.c.ultima, Variante.stock_actual.desc())
    )
    total = session.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))
    items = []
    for variante, nombre, fecha in session.execute(consulta.limit(limite)):
        item = {
            "variante_id": variante.id,
            "sku": variante.sku,
            "producto": nombre,
            "stock_actual": variante.stock_actual,
            "ultima_venta": fecha,
            "dias_sin_venta": (hoy - informes.a_local(fecha, zona).date()).days if fecha else None,
        }
        if ver_costos:
            item["valor_costo"] = precision.importe_linea(
                variante.precio_compra, variante.stock_actual
            )
        items.append(item)
    return {"dias": dias, "total": total, "items": items}


def inventario(session: Session, *, ver_costos: bool) -> dict:
    agotado = case((Variante.stock_actual == 0, 1), else_=0)
    bajo = case(
        (and_(Variante.stock_actual > 0, Variante.stock_actual <= Variante.stock_minimo), 1),
        else_=0,
    )
    filas = session.execute(
        select(
            func.coalesce(Categoria.nombre, "Sin categoría"),
            func.count(Variante.id),
            func.coalesce(func.sum(Variante.stock_actual), 0),
            func.sum(agotado),
            func.sum(bajo),
            func.coalesce(func.sum(Variante.stock_actual * Variante.precio_compra), 0),
            func.coalesce(func.sum(Variante.stock_actual * Variante.precio_venta), 0),
        )
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .where(Variante.activo.is_(True), Producto.activo.is_(True))
        .group_by(Categoria.id, Categoria.nombre)
        .order_by(func.coalesce(func.sum(Variante.stock_actual * Variante.precio_venta), 0).desc())
    ).all()
    categorias = []
    for nombre, variantes, unidades, agotadas, bajas, costo, venta in filas:
        item = {
            "categoria": nombre,
            "variantes": int(variantes),
            "unidades": int(unidades),
            "agotadas": int(agotadas or 0),
            "stock_bajo": int(bajas or 0),
        }
        if ver_costos:
            item["valor_costo"] = precision.dinero(costo)
            item["valor_venta"] = precision.dinero(venta)
        categorias.append(item)
    return {"categorias": categorias}

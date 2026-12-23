"""Dashboard, alertas e informes.

Fuentes de verdad:
- Stock y valor del inventario: ``variantes`` (que por diseño coincide con la suma de
  ``movimientos_stock``; ver services/conciliacion.py).
- Ventas: ``ventas`` y ``detalle_ventas`` confirmadas (las anuladas se informan aparte).
- Entradas y salidas: ``movimientos_stock``.

Fechas: los filtros y los agrupamientos por día/mes usan la zona horaria del negocio
(la base guarda UTC). Los importes se devuelven como Decimal exacto.

Valor del inventario: a costo (``precio_compra`` actual) y a precio de venta actual.
Con ``al=<fecha>`` las unidades se reconstruyen desde el libro de movimientos al cierre de
ese día, valorizadas a los costos actuales.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, distinct, func, literal, select, text
from sqlalchemy.orm import Session

from app import precision
from app.models import (
    Categoria,
    DetalleVenta,
    MovimientoStock,
    Producto,
    ProductoProveedor,
    Proveedor,
    Usuario,
    Variante,
    Venta,
)
from app.services import stock
from app.services.catalogo import estado_stock

CERO = Decimal("0.00")
CENTAVO = Decimal("0.01")


def _dinero(valor) -> Decimal:
    return precision.dinero(valor)


def _entero(valor) -> int:
    return int(valor or 0)


def variacion_porcentual(actual: Decimal | int, anterior: Decimal | int) -> Decimal | None:
    if not anterior:
        return None
    return precision.porcentaje(
        precision.a_decimal(actual) - precision.a_decimal(anterior), anterior
    )


# ------------------------------------------------------------------ períodos y fechas
def a_local(fecha_utc: datetime, zona: ZoneInfo) -> datetime:
    return fecha_utc.replace(tzinfo=UTC).astimezone(zona)


def hoy_local(zona: ZoneInfo) -> date:
    return datetime.now(zona).date()


# ------------------------------------------------------------------ filtros comunes
def _variantes_vigentes():
    return and_(Variante.activo.is_(True), Producto.activo.is_(True))


# ------------------------------------------------------------------ indicadores de stock
def indicadores_stock(session: Session, *, ver_costos: bool) -> dict:
    fila = session.execute(
        select(
            func.count(distinct(Producto.id)),
            func.count(Variante.id),
            func.coalesce(func.sum(Variante.stock_actual), 0),
            func.sum(case((Variante.stock_actual == 0, 1), else_=0)),
            func.sum(
                case(
                    (
                        and_(
                            Variante.stock_actual > 0,
                            Variante.stock_actual <= Variante.stock_minimo,
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.coalesce(func.sum(Variante.stock_actual * Variante.precio_compra), 0),
        )
        .join(Producto, Producto.id == Variante.producto_id)
        .where(_variantes_vigentes())
    ).one()
    datos = {
        "productos_activos": _entero(fila[0]),
        "variantes_activas": _entero(fila[1]),
        "unidades_disponibles": _entero(fila[2]),
        "variantes_agotadas": _entero(fila[3]),
        "variantes_stock_bajo": _entero(fila[4]),
    }
    if ver_costos:
        datos["valor_inventario_costo"] = _dinero(fila[5])
    return datos


# ------------------------------------------------------------------ alertas
def consulta_alertas(*, tipo: str = "todas", categoria_id: int | None = None):
    agotado = Variante.stock_actual == 0
    bajo = and_(Variante.stock_actual > 0, Variante.stock_actual <= Variante.stock_minimo)
    condicion = {"agotado": agotado, "bajo": bajo}.get(tipo, agotado | bajo)
    consulta = (
        select(Variante, Producto.nombre, Categoria.nombre.label("categoria_nombre"))
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .where(_variantes_vigentes(), condicion)
    )
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)
    # Primero los agotados, luego los más lejos de su mínimo.
    return consulta.order_by(
        case((agotado, 0), else_=1),
        (Variante.stock_actual - Variante.stock_minimo),
        Producto.nombre,
        Variante.id,
    )


def proveedores_por_producto(session: Session, producto_ids: set[int]) -> dict[int, list[str]]:
    if not producto_ids:
        return {}
    filas = session.execute(
        select(ProductoProveedor.producto_id, Proveedor.nombre_comercial)
        .join(Proveedor, Proveedor.id == ProductoProveedor.proveedor_id)
        .where(ProductoProveedor.producto_id.in_(producto_ids), Proveedor.activo.is_(True))
        .order_by(Proveedor.nombre_comercial)
    ).all()
    resultado: dict[int, list[str]] = {}
    for producto_id, nombre in filas:
        resultado.setdefault(producto_id, []).append(nombre)
    return resultado


def serializar_alerta(
    variante: Variante, producto_nombre: str, categoria: str | None, proveedores: list[str]
) -> dict:
    estado = estado_stock(variante)
    sugerido = (
        2 * variante.stock_minimo - variante.stock_actual if variante.stock_minimo > 0 else None
    )
    return {
        "variante_id": variante.id,
        "producto_id": variante.producto_id,
        "producto": producto_nombre,
        "categoria": categoria,
        "sku": variante.sku,
        "atributos": variante.atributos or {},
        "estado": estado,
        "stock_actual": variante.stock_actual,
        "stock_minimo": variante.stock_minimo,
        "reposicion_sugerida": sugerido,
        "proveedores": proveedores,
    }


# ------------------------------------------------------------------ ventas
def _ventas_del_periodo(inicio: datetime, fin: datetime, categoria_id: int | None):
    """Una fila por venta con su importe, descuento, unidades y costo."""
    unidades = func.sum(DetalleVenta.cantidad).label("unidades")
    costo = func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad).label("costo")
    # El período se filtra acá: si no, MySQL agrupa los ítems de TODA la historia.
    por_venta = (
        select(DetalleVenta.venta_id, unidades, costo)
        .join(Venta, Venta.id == DetalleVenta.venta_id)
        .where(Venta.fecha >= inicio, Venta.fecha < fin)
        .group_by(DetalleVenta.venta_id)
    )
    if categoria_id is None:
        items = por_venta.subquery()
        importe, descuento = Venta.total, Venta.descuento
    else:
        items = (
            por_venta.add_columns(func.sum(DetalleVenta.subtotal).label("importe"))
            .join(Variante, Variante.id == DetalleVenta.variante_id)
            .join(Producto, Producto.id == Variante.producto_id)
            .where(Producto.categoria_id == categoria_id)
            .subquery()
        )
        importe, descuento = items.c.importe, literal(CERO)
    return (
        select(
            Venta.id,
            Venta.fecha,
            Venta.estado,
            Venta.metodo_pago,
            Venta.usuario_id,
            importe.label("importe"),
            descuento.label("descuento"),
            items.c.unidades,
            items.c.costo,
        )
        .join(items, items.c.venta_id == Venta.id)
        .subquery()
    )


def _dias(desde: date, hasta: date) -> list[date]:
    return [desde + timedelta(days=n) for n in range((hasta - desde).days + 1)]


def dia_local(fecha, desde: date, hasta: date, zona: ZoneInfo):
    """Expresión SQL: día del negocio al que pertenece una fecha guardada en UTC.

    No usa CONVERT_TZ porque MySQL suele venir sin las zonas horarias cargadas. Los días
    seguidos de 24 horas se cuentan desde el primero; los de 23 o 25 (cambio de horario) van
    cada uno por su cuenta.
    """
    tramos: list[dict] = []
    for dia in _dias(desde, hasta):
        inicio, fin = stock.rango_utc(dia, dia, zona)
        normal = fin - inicio == timedelta(days=1)
        if tramos and normal and tramos[-1]["normal"]:
            tramos[-1]["fin"] = fin
        else:
            tramos.append({"dia": dia, "inicio": inicio, "fin": fin, "normal": normal})
    return case(
        *(
            (
                fecha < t["fin"],
                func.adddate(
                    t["dia"],
                    func.timestampdiff(text("DAY"), t["inicio"], fecha) if t["normal"] else 0,
                ),
            )
            for t in tramos
        )
    )


def _totales(filas, *, ver_costos: bool) -> dict:
    """Suma los subtotales que devolvió la base para un mismo grupo."""
    cantidad = sum(f.ventas for f in filas)
    importe = sum((f.importe for f in filas), CERO)
    datos = {
        "cantidad_ventas": cantidad,
        "unidades": sum(_entero(f.unidades) for f in filas),
        "importe_total": _dinero(importe),
        "descuentos": _dinero(sum((f.descuento for f in filas), CERO)),
        "ticket_promedio": precision.promedio(importe, cantidad),
    }
    if ver_costos:
        costo = sum((f.costo for f in filas), CERO)
        datos["costo_total"] = _dinero(costo)
        datos["margen"] = _dinero(importe - costo)
    return datos


def _etiquetas(session: Session, agrupar: str, claves) -> dict[str, str]:
    if agrupar != "usuario":
        return {}
    filas = session.execute(
        select(Usuario.id, Usuario.nombre).where(Usuario.id.in_([int(c) for c in claves]))
    )
    return {str(id_): nombre for id_, nombre in filas}


def resumen_ventas(
    session: Session,
    *,
    desde: date,
    hasta: date,
    zona: ZoneInfo,
    categoria_id: int | None = None,
    agrupar: str = "dia",
    ver_costos: bool = False,
) -> dict:
    """Ventas confirmadas del período (anuladas aparte), totales y agrupamiento.

    Sin categoría: importes por venta (incluyen descuentos). Con categoría: importes por
    ítem de esa categoría, antes de descuentos (el descuento es de la venta completa).
    """
    ventas = _ventas_del_periodo(*stock.rango_utc(desde, hasta, zona), categoria_id)
    grupo = {
        "dia": lambda: dia_local(ventas.c.fecha, desde, hasta, zona),
        "mes": lambda: func.date_format(dia_local(ventas.c.fecha, desde, hasta, zona), "%Y-%m"),
        "metodo_pago": lambda: ventas.c.metodo_pago,
        "usuario": lambda: ventas.c.usuario_id,
    }[agrupar]()
    filas = session.execute(
        select(
            grupo.label("grupo"),
            ventas.c.estado,
            func.count().label("ventas"),
            func.sum(ventas.c.importe).label("importe"),
            func.sum(ventas.c.descuento).label("descuento"),
            func.sum(ventas.c.unidades).label("unidades"),
            func.sum(ventas.c.costo).label("costo"),
        )
        .group_by(text("grupo"), ventas.c.estado)
        .order_by(func.min(ventas.c.id))
    ).all()
    confirmadas = [f for f in filas if f.estado == "confirmada"]
    anuladas = [f for f in filas if f.estado == "anulada"]

    por_grupo: dict[str, list] = {}
    if agrupar in ("dia", "mes"):  # los períodos sin ventas aparecen en cero
        for dia in _dias(desde, hasta):
            por_grupo[dia.isoformat() if agrupar == "dia" else f"{dia:%Y-%m}"] = []
    for fila in confirmadas:
        por_grupo.setdefault(str(fila.grupo), []).append(fila)
    etiquetas = _etiquetas(session, agrupar, por_grupo)

    return {
        "periodo": {"desde": desde, "hasta": hasta, "zona_horaria": zona.key},
        "categoria_id": categoria_id,
        "agrupado_por": agrupar,
        "totales": _totales(confirmadas, ver_costos=ver_costos),
        "anuladas": {
            "cantidad_ventas": sum(f.ventas for f in anuladas),
            "importe_total": _dinero(sum((f.importe for f in anuladas), CERO)),
        },
        "serie": [
            {
                "grupo": clave,
                "etiqueta": etiquetas.get(clave, clave),
                **_totales(del_grupo, ver_costos=ver_costos),
            }
            for clave, del_grupo in por_grupo.items()
        ],
    }


def mas_vendidos(
    session: Session,
    *,
    desde: date,
    hasta: date,
    zona: ZoneInfo,
    categoria_id: int | None = None,
    limite: int = 10,
    por: str = "unidades",
    ver_costos: bool = False,
) -> list[dict]:
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    unidades = func.sum(DetalleVenta.cantidad).label("unidades")
    importe = func.sum(DetalleVenta.subtotal).label("importe")
    costo = func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad).label("costo")
    consulta = (
        select(
            Producto.id,
            Producto.nombre,
            Categoria.nombre.label("categoria"),
            unidades,
            importe,
            costo,
            func.count(distinct(Venta.id)).label("ventas"),
        )
        .join(Variante, Variante.producto_id == Producto.id)
        .join(DetalleVenta, DetalleVenta.variante_id == Variante.id)
        .join(Venta, Venta.id == DetalleVenta.venta_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .where(Venta.estado == "confirmada", Venta.fecha >= inicio, Venta.fecha < fin)
        .group_by(Producto.id, Producto.nombre, Categoria.nombre)
    )
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)
    orden = (
        (importe.desc(), unidades.desc()) if por == "importe" else (unidades.desc(), importe.desc())
    )
    filas = session.execute(consulta.order_by(*orden, Producto.nombre).limit(limite)).all()
    resultado = []
    for posicion, f in enumerate(filas, start=1):
        item = {
            "posicion": posicion,
            "producto_id": f.id,
            "producto": f.nombre,
            "categoria": f.categoria,
            "unidades": _entero(f.unidades),
            "importe": _dinero(f.importe),
            "ventas": _entero(f.ventas),
        }
        if ver_costos:
            item["margen"] = _dinero(f.importe - f.costo)
        resultado.append(item)
    return resultado


# ------------------------------------------------------------------ movimientos
def resumen_movimientos(
    session: Session, *, desde: date, hasta: date, zona: ZoneInfo, categoria_id: int | None = None
) -> dict:
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    filtro = [MovimientoStock.fecha >= inicio, MovimientoStock.fecha < fin]
    base = (
        select(
            MovimientoStock.tipo,
            MovimientoStock.signo,
            func.count(),
            func.sum(MovimientoStock.cantidad),
        )
        .join(Variante, Variante.id == MovimientoStock.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .where(*filtro)
    )
    if categoria_id is not None:
        base = base.where(Producto.categoria_id == categoria_id)
    por_tipo = [
        {
            "tipo": tipo,
            "tipo_etiqueta": stock.ETIQUETAS.get(tipo, tipo),
            "sentido": "entrada" if signo > 0 else "salida",
            "movimientos": _entero(cantidad_mov),
            "unidades": _entero(unidades),
        }
        for tipo, signo, cantidad_mov, unidades in session.execute(
            base.group_by(MovimientoStock.tipo, MovimientoStock.signo).order_by(
                MovimientoStock.tipo
            )
        ).all()
    ]
    entradas = sum(t["unidades"] for t in por_tipo if t["sentido"] == "entrada")
    salidas = sum(t["unidades"] for t in por_tipo if t["sentido"] == "salida")
    return {
        "periodo": {"desde": desde, "hasta": hasta, "zona_horaria": zona.key},
        "categoria_id": categoria_id,
        "por_tipo": por_tipo,
        "totales": {
            "unidades_entrada": entradas,
            "unidades_salida": salidas,
            "neto": entradas - salidas,
        },
    }


def consulta_movimientos_por_variante(
    *, inicio: datetime, fin: datetime, categoria_id: int | None = None
):
    entradas = func.sum(case((MovimientoStock.signo == 1, MovimientoStock.cantidad), else_=0))
    salidas = func.sum(case((MovimientoStock.signo == -1, MovimientoStock.cantidad), else_=0))
    consulta = (
        select(
            Variante.id,
            Variante.sku,
            Producto.nombre,
            entradas.label("entradas"),
            salidas.label("salidas"),
            func.count().label("movimientos"),
        )
        .select_from(MovimientoStock)
        .join(Variante, Variante.id == MovimientoStock.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .where(MovimientoStock.fecha >= inicio, MovimientoStock.fecha < fin)
        .group_by(Variante.id, Variante.sku, Producto.nombre)
    )
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)
    return consulta


def serializar_movimiento_variante(fila) -> dict:
    return {
        "variante_id": fila.id,
        "sku": fila.sku,
        "producto": fila.nombre,
        "movimientos": _entero(fila.movimientos),
        "unidades_entrada": _entero(fila.entradas),
        "unidades_salida": _entero(fila.salidas),
        "neto": _entero(fila.entradas) - _entero(fila.salidas),
    }


# ------------------------------------------------------------------ inventario y valor
def consulta_inventario(*, categoria_id: int | None = None, incluir_inactivos: bool = False):
    consulta = (
        select(Variante, Producto.nombre, Categoria.nombre.label("categoria"))
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
    )
    if not incluir_inactivos:
        consulta = consulta.where(_variantes_vigentes())
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)
    return consulta


def totales_inventario(session: Session, consulta, *, ver_costos: bool) -> dict:
    sub = consulta.subquery()
    fila = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(sub.c.stock_actual), 0),
            func.coalesce(func.sum(sub.c.stock_actual * sub.c.precio_compra), 0),
            func.coalesce(func.sum(sub.c.stock_actual * sub.c.precio_venta), 0),
        )
    ).one()
    datos = {
        "variantes": _entero(fila[0]),
        "unidades": _entero(fila[1]),
        "valor_venta": _dinero(fila[3]),
    }
    if ver_costos:
        datos["valor_costo"] = _dinero(fila[2])
        datos["margen_potencial"] = _dinero(fila[3] - fila[2])
    return datos


def serializar_inventario(fila, *, ver_costos: bool) -> dict:
    variante = fila[0]
    datos = {
        "variante_id": variante.id,
        "producto": fila.nombre,
        "categoria": fila.categoria,
        "sku": variante.sku,
        "atributos": variante.atributos or {},
        "stock_actual": variante.stock_actual,
        "stock_minimo": variante.stock_minimo,
        "estado": estado_stock(variante),
        "precio_venta": variante.precio_venta,
        "valor_venta": _dinero(variante.stock_actual * variante.precio_venta),
        "activo": bool(variante.activo),
    }
    if ver_costos:
        datos["precio_compra"] = variante.precio_compra
        datos["valor_costo"] = _dinero(variante.stock_actual * variante.precio_compra)
    return datos


def valor_inventario(
    session: Session, *, zona: ZoneInfo, categoria_id: int | None = None, al: date | None = None
) -> dict:
    """Valor por categoría. Con ``al``: unidades reconstruidas desde los movimientos."""
    if al is None:
        unidades = Variante.stock_actual
        origen = None
    else:
        _, fin = stock.rango_utc(None, al, zona)
        origen = (
            select(
                MovimientoStock.variante_id.label("variante_id"),
                func.sum(MovimientoStock.signo * MovimientoStock.cantidad).label("unidades"),
            )
            .where(MovimientoStock.fecha < fin)
            .group_by(MovimientoStock.variante_id)
            .subquery()
        )
        unidades = func.coalesce(origen.c.unidades, 0)

    consulta = (
        select(
            Categoria.id,
            Categoria.nombre,
            func.coalesce(func.sum(unidades), 0),
            func.coalesce(func.sum(unidades * Variante.precio_compra), 0),
            func.coalesce(func.sum(unidades * Variante.precio_venta), 0),
        )
        .select_from(Variante)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .where(_variantes_vigentes())
        .group_by(Categoria.id, Categoria.nombre)
        .order_by(Categoria.nombre)
    )
    if origen is not None:
        consulta = consulta.outerjoin(origen, origen.c.variante_id == Variante.id)
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)

    categorias = [
        {
            "categoria_id": f[0],
            "categoria": f[1] or "Sin categoría",
            "unidades": _entero(f[2]),
            "valor_costo": _dinero(f[3]),
            "valor_venta": _dinero(f[4]),
            "margen_potencial": _dinero(f[4] - f[3]),
        }
        for f in session.execute(consulta).all()
    ]
    totales = {
        "unidades": sum(c["unidades"] for c in categorias),
        "valor_costo": _dinero(sum((c["valor_costo"] for c in categorias), CERO)),
        "valor_venta": _dinero(sum((c["valor_venta"] for c in categorias), CERO)),
    }
    totales["margen_potencial"] = _dinero(totales["valor_venta"] - totales["valor_costo"])
    return {
        "al": al,
        "valorizado_a": "costos y precios actuales",
        "categoria_id": categoria_id,
        "categorias": categorias,
        "totales": totales,
    }

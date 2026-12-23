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

from collections import OrderedDict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, distinct, func, select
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


def clave_grupo(fecha_utc: datetime, zona: ZoneInfo, agrupar: str) -> str:
    local = a_local(fecha_utc, zona)
    return local.strftime("%Y-%m") if agrupar == "mes" else local.date().isoformat()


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
def _rango(zona: ZoneInfo, desde: date, hasta: date) -> tuple[datetime, datetime]:
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    return inicio, fin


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
    inicio, fin = _rango(zona, desde, hasta)
    costo_items = func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad)

    if categoria_id is None:
        detalle = (
            select(
                DetalleVenta.venta_id,
                func.sum(DetalleVenta.cantidad).label("unidades"),
                costo_items.label("costo"),
            )
            # El período también acá: si no, MySQL agrupa los ítems de TODA la historia.
            .join(Venta, Venta.id == DetalleVenta.venta_id)
            .where(Venta.fecha >= inicio, Venta.fecha < fin)
            .group_by(DetalleVenta.venta_id)
            .subquery()
        )
        filas = session.execute(
            select(
                Venta.id,
                Venta.fecha,
                Venta.estado,
                Venta.metodo_pago,
                Venta.usuario_id,
                Venta.subtotal,
                Venta.descuento,
                Venta.total,
                detalle.c.unidades,
                detalle.c.costo,
            )
            .join(detalle, detalle.c.venta_id == Venta.id)
            .where(Venta.fecha >= inicio, Venta.fecha < fin)
        ).all()
        registros = [
            {
                "venta_id": f.id,
                "fecha": f.fecha,
                "estado": f.estado,
                "metodo_pago": f.metodo_pago,
                "usuario_id": f.usuario_id,
                "importe": f.total,
                "descuento": f.descuento,
                "unidades": _entero(f.unidades),
                "costo": _dinero(f.costo),
            }
            for f in filas
        ]
    else:
        filas = session.execute(
            select(
                Venta.id,
                Venta.fecha,
                Venta.estado,
                Venta.metodo_pago,
                Venta.usuario_id,
                func.sum(DetalleVenta.subtotal),
                func.sum(DetalleVenta.cantidad),
                costo_items,
            )
            .join(DetalleVenta, DetalleVenta.venta_id == Venta.id)
            .join(Variante, Variante.id == DetalleVenta.variante_id)
            .join(Producto, Producto.id == Variante.producto_id)
            .where(Venta.fecha >= inicio, Venta.fecha < fin, Producto.categoria_id == categoria_id)
            .group_by(Venta.id, Venta.fecha, Venta.estado, Venta.metodo_pago, Venta.usuario_id)
        ).all()
        registros = [
            {
                "venta_id": f[0],
                "fecha": f[1],
                "estado": f[2],
                "metodo_pago": f[3],
                "usuario_id": f[4],
                "importe": _dinero(f[5]),
                "descuento": CERO,
                "unidades": _entero(f[6]),
                "costo": _dinero(f[7]),
            }
            for f in filas
        ]

    confirmadas = [r for r in registros if r["estado"] == "confirmada"]
    anuladas = [r for r in registros if r["estado"] == "anulada"]

    def acumular(lista):
        total = sum((r["importe"] for r in lista), CERO)
        datos = {
            "cantidad_ventas": len(lista),
            "unidades": sum(r["unidades"] for r in lista),
            "importe_total": _dinero(total),
            "descuentos": _dinero(sum((r["descuento"] for r in lista), CERO)),
            "ticket_promedio": precision.promedio(total, len(lista)),
        }
        if ver_costos:
            costo = sum((r["costo"] for r in lista), CERO)
            datos["costo_total"] = _dinero(costo)
            datos["margen"] = _dinero(total - costo)
        return datos

    grupos: OrderedDict[str, list] = OrderedDict()
    if agrupar in ("dia", "mes"):
        actual = desde
        while actual <= hasta:  # períodos sin ventas aparecen en cero (serie continua)
            clave = actual.strftime("%Y-%m") if agrupar == "mes" else actual.isoformat()
            grupos.setdefault(clave, [])
            actual += timedelta(days=1)
        for r in confirmadas:
            grupos.setdefault(clave_grupo(r["fecha"], zona, agrupar), []).append(r)
    else:
        campo = {"metodo_pago": "metodo_pago", "usuario": "usuario_id"}[agrupar]
        for r in confirmadas:
            grupos.setdefault(str(r[campo]), []).append(r)

    nombres_usuarios = {}
    if agrupar == "usuario" and grupos:
        nombres_usuarios = dict(
            session.execute(
                select(Usuario.id, Usuario.nombre).where(Usuario.id.in_([int(k) for k in grupos]))
            ).all()
        )
    serie = []
    for clave, lista in grupos.items():
        etiqueta = nombres_usuarios.get(int(clave), clave) if agrupar == "usuario" else clave
        serie.append({"grupo": clave, "etiqueta": etiqueta, **acumular(lista)})

    return {
        "periodo": {"desde": desde, "hasta": hasta, "zona_horaria": zona.key},
        "categoria_id": categoria_id,
        "agrupado_por": agrupar,
        "totales": acumular(confirmadas),
        "anuladas": {
            "cantidad_ventas": len(anuladas),
            "importe_total": _dinero(sum((r["importe"] for r in anuladas), CERO)),
        },
        "serie": serie,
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
    inicio, fin = _rango(zona, desde, hasta)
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
    inicio, fin = _rango(zona, desde, hasta)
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

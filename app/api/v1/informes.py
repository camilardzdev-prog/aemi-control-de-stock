"""Dashboard, alertas e informes.

- /dashboard y /alertas: cualquier usuario con productos.ver; cada bloque del dashboard
  aparece solo si el rol tiene el permiso correspondiente.
- /informes/*: permiso informes.ver. Los costos se incluyen solo con productos.ver_costos.
"""

from __future__ import annotations

from datetime import date, timedelta

from flask import jsonify, request

from app.api.parametros import entero_de, fecha_de
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.errors import PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.models import Categoria, MovimientoStock, Producto, Variante
from app.security.permisos import puede, requiere_permiso
from app.services import informes, stock

MAX_DIAS_PERIODO = 3 * 366
AGRUPACIONES = ("dia", "mes", "metodo_pago", "usuario")


# ------------------------------------------------------------------ parámetros
def periodo_pedido(zona, *, dias_defecto: int = 30) -> tuple[date, date]:
    hasta = fecha_de("hasta") or informes.hoy_local(zona)
    desde = fecha_de("desde") or hasta - timedelta(days=dias_defecto - 1)
    if desde > hasta:
        raise ValidacionError(details={"campos": {"desde": "Debe ser anterior o igual a 'hasta'."}})
    if (hasta - desde).days >= MAX_DIAS_PERIODO:
        raise ValidacionError(
            details={"campos": {"desde": f"El período no puede superar {MAX_DIAS_PERIODO} días."}}
        )
    return desde, hasta


def categoria_pedida() -> int | None:
    categoria_id = entero_de("categoria_id", minimo=1, maximo=10**9)
    if categoria_id is not None and db.session.get(Categoria, categoria_id) is None:
        raise ValidacionError(details={"campos": {"categoria_id": "La categoría no existe."}})
    return categoria_id


def ok_con(cuerpo: dict, estado: int = 200):
    """Respuesta paginada con bloques adicionales (totales/resumen) junto a data y meta."""
    return jsonify(cuerpo), estado


# ------------------------------------------------------------------ dashboard
def _serie_diaria(resumen: dict) -> list[dict]:
    return [
        {
            "fecha": p["grupo"],
            "importe_total": p["importe_total"],
            "cantidad_ventas": p["cantidad_ventas"],
        }
        for p in resumen["serie"]
    ]


@bp.get("/dashboard")
@requiere_permiso("productos.ver")
def dashboard():
    zona = stock.zona_horaria_negocio(db.session)
    dias = entero_de("dias", 30, minimo=1, maximo=366)
    hasta = informes.hoy_local(zona)
    desde = hasta - timedelta(days=dias - 1)
    ver_costos = puede("productos.ver_costos")

    datos: dict = {
        "periodo": {"desde": desde, "hasta": hasta, "dias": dias, "zona_horaria": zona.key},
        "stock": informes.indicadores_stock(db.session, ver_costos=ver_costos),
    }

    alertas = db.session.execute(informes.consulta_alertas().limit(5)).all()
    proveedores = informes.proveedores_por_producto(db.session, {f[0].producto_id for f in alertas})
    datos["alertas"] = {
        "agotadas": datos["stock"]["variantes_agotadas"],
        "stock_bajo": datos["stock"]["variantes_stock_bajo"],
        "primeras": [
            informes.serializar_alerta(
                f[0], f[1], f.categoria_nombre, proveedores.get(f[0].producto_id, [])
            )
            for f in alertas
        ],
    }

    if puede("ventas.ver"):
        actual = informes.resumen_ventas(
            db.session, desde=desde, hasta=hasta, zona=zona, ver_costos=ver_costos
        )
        anterior = informes.resumen_ventas(
            db.session,
            desde=desde - timedelta(days=dias),
            hasta=desde - timedelta(days=1),
            zona=zona,
        )
        totales = actual["totales"]
        datos["ventas"] = {
            **totales,
            "variacion_importe_pct": informes.variacion_porcentual(
                totales["importe_total"], anterior["totales"]["importe_total"]
            ),
            "variacion_cantidad_pct": informes.variacion_porcentual(
                totales["cantidad_ventas"], anterior["totales"]["cantidad_ventas"]
            ),
            "serie": _serie_diaria(actual),
            "serie_anterior": _serie_diaria(anterior),
        }
        datos["mas_vendidos"] = informes.mas_vendidos(
            db.session, desde=desde, hasta=hasta, zona=zona, limite=5, ver_costos=ver_costos
        )

    if puede("movimientos.ver"):
        filas = db.session.execute(
            stock.consulta_historial().order_by(MovimientoStock.id.desc()).limit(5)
        ).all()
        datos["ultimos_movimientos"] = [
            stock.serializar_movimiento(f[0], f[1], f[2], f.usuario_nombre) for f in filas
        ]
    return ok(datos)


# ------------------------------------------------------------------ alertas
@bp.get("/alertas")
@requiere_permiso("productos.ver")
def alertas_listar():
    tipo = request.args.get("tipo", "todas")
    if tipo not in ("todas", "agotado", "bajo"):
        raise ValidacionError(details={"campos": {"tipo": "Valores: todas, agotado, bajo"}})
    consulta = informes.consulta_alertas(tipo=tipo, categoria_id=categoria_pedida())
    paginacion = parametros_paginacion()
    filas = db.session.execute(
        consulta.limit(paginacion.por_pagina).offset(paginacion.offset)
    ).all()
    proveedores = informes.proveedores_por_producto(db.session, {f[0].producto_id for f in filas})

    return paginado(
        db.session,
        consulta,
        paginacion,
        lambda f: informes.serializar_alerta(
            f[0], f[1], f.categoria_nombre, proveedores.get(f[0].producto_id, [])
        ),
        escalares=False,
    )


# ------------------------------------------------------------------ informes
@bp.get("/informes/inventario")
@requiere_permiso("informes.ver")
def informe_inventario():
    ver_costos = puede("productos.ver_costos")
    incluir_inactivos = request.args.get("incluir_inactivos") == "1"
    consulta = informes.consulta_inventario(
        categoria_id=categoria_pedida(), incluir_inactivos=incluir_inactivos
    )
    totales = informes.totales_inventario(db.session, consulta, ver_costos=ver_costos)
    orden = {"producto": Producto.nombre, "sku": Variante.sku, "stock": Variante.stock_actual}
    consulta = consulta.order_by(*parametro_orden(orden, "producto"), Variante.id)
    respuesta, estado = paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: informes.serializar_inventario(f, ver_costos=ver_costos),
        escalares=False,
    )
    cuerpo = respuesta.get_json()
    cuerpo["totales"] = totales
    return ok_con(cuerpo, estado)


@bp.get("/informes/movimientos")
@requiere_permiso("informes.ver")
def informe_movimientos():
    zona = stock.zona_horaria_negocio(db.session)
    desde, hasta = periodo_pedido(zona)
    categoria_id = categoria_pedida()
    resumen = informes.resumen_movimientos(
        db.session, desde=desde, hasta=hasta, zona=zona, categoria_id=categoria_id
    )
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    consulta = informes.consulta_movimientos_por_variante(
        inicio=inicio, fin=fin, categoria_id=categoria_id
    )
    consulta = consulta.order_by(Producto.nombre, Variante.sku)
    respuesta, estado = paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        informes.serializar_movimiento_variante,
        escalares=False,
    )
    cuerpo = respuesta.get_json()
    cuerpo["resumen"] = resumen
    return ok_con(cuerpo, estado)


@bp.get("/informes/ventas")
@requiere_permiso("informes.ver")
def informe_ventas():
    zona = stock.zona_horaria_negocio(db.session)
    desde, hasta = periodo_pedido(zona)
    agrupar = request.args.get("agrupar", "dia")
    if agrupar not in AGRUPACIONES:
        raise ValidacionError(
            details={"campos": {"agrupar": f"Valores: {', '.join(AGRUPACIONES)}"}}
        )
    return ok(
        informes.resumen_ventas(
            db.session,
            desde=desde,
            hasta=hasta,
            zona=zona,
            categoria_id=categoria_pedida(),
            agrupar=agrupar,
            ver_costos=puede("productos.ver_costos"),
        )
    )


@bp.get("/informes/mas-vendidos")
@requiere_permiso("informes.ver")
def informe_mas_vendidos():
    zona = stock.zona_horaria_negocio(db.session)
    desde, hasta = periodo_pedido(zona)
    por = request.args.get("por", "unidades")
    if por not in ("unidades", "importe"):
        raise ValidacionError(details={"campos": {"por": "Valores: unidades, importe"}})
    return ok(
        {
            "periodo": {"desde": desde, "hasta": hasta, "zona_horaria": zona.key},
            "por": por,
            "productos": informes.mas_vendidos(
                db.session,
                desde=desde,
                hasta=hasta,
                zona=zona,
                categoria_id=categoria_pedida(),
                limite=entero_de("limite", 10, minimo=1, maximo=100),
                por=por,
                ver_costos=puede("productos.ver_costos"),
            ),
        }
    )


@bp.get("/informes/valor-inventario")
@requiere_permiso("informes.ver")
def informe_valor_inventario():
    if not puede("productos.ver_costos"):
        raise PermisoDenegadoError("El valor del inventario a costo requiere ver costos.")
    zona = stock.zona_horaria_negocio(db.session)
    al = fecha_de("al")
    if al and al > informes.hoy_local(zona):
        raise ValidacionError(details={"campos": {"al": "No puede ser una fecha futura."}})
    return ok(
        informes.valor_inventario(db.session, zona=zona, categoria_id=categoria_pedida(), al=al)
    )


# ------------------------------------------------------------------ análisis (panel BI)
@bp.get("/analisis/ventas")
@requiere_permiso("informes.ver")
def analisis_ventas():
    """Serie de ventas (día/semana/mes) y comparación con el período anterior."""
    from app.services import analisis

    agrupar = request.args.get("agrupar", "dia")
    if agrupar not in analisis.AGRUPACIONES:
        raise ValidacionError(details={"campos": {"agrupar": "Valores: dia, semana, mes"}})
    zona = stock.zona_horaria_negocio(db.session)
    desde, hasta = periodo_pedido(zona)
    if agrupar == "dia" and (hasta - desde).days > 186:
        raise ValidacionError(
            details={"campos": {"agrupar": "Para más de 6 meses, agrupá por semana o mes."}}
        )
    return ok(
        analisis.comparativa(
            db.session, desde, hasta, agrupar, ver_costos=puede("productos.ver_costos")
        )
    )


@bp.get("/analisis/participacion")
@requiere_permiso("informes.ver")
def analisis_participacion():
    from app.services import analisis

    zona = stock.zona_horaria_negocio(db.session)
    desde, hasta = periodo_pedido(zona)
    return ok(
        analisis.participacion(db.session, desde, hasta, ver_costos=puede("productos.ver_costos"))
    )


@bp.get("/analisis/baja-rotacion")
@requiere_permiso("informes.ver")
def analisis_baja_rotacion():
    from app.services import analisis

    return ok(
        analisis.baja_rotacion(
            db.session,
            dias=entero_de("dias", 60, minimo=7, maximo=730),
            limite=entero_de("limite", 20, minimo=1, maximo=100),
            ver_costos=puede("productos.ver_costos"),
        )
    )


@bp.get("/analisis/inventario")
@requiere_permiso("informes.ver")
def analisis_inventario():
    from app.services import analisis

    return ok(analisis.inventario(db.session, ver_costos=puede("productos.ver_costos")))

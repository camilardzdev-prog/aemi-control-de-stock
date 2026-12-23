"""Exportación de informes a Excel o CSV.

Requiere informes.exportar, y las columnas de costos, además, productos.ver_costos. Cada
exportación queda en la auditoría.
"""

from __future__ import annotations

from datetime import datetime

from flask import Response, request

from app.api.parametros import entero_de, fecha_de
from app.api.v1 import bp
from app.api.v1.informes import categoria_pedida, periodo_pedido
from app.api.v1.movimientos import historial_filtrado
from app.api.v1.ventas import ventas_filtradas
from app.errors import NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.marca import PREFIJO_ARCHIVOS
from app.security.permisos import puede, requiere_permiso
from app.services import auditoria, exportaciones, informes, planillas, stock
from app.services.transacciones import ejecutar_transaccion
from app.tiempo import ahora_utc


def formato_pedido() -> tuple[str, str]:
    formato = request.args.get("formato", "xlsx")
    if formato not in ("xlsx", "csv"):
        raise ValidacionError(details={"campos": {"formato": "Valores: xlsx, csv"}})
    separador = request.args.get("separador", ",")
    if separador not in (",", ";"):
        raise ValidacionError(details={"campos": {"separador": "Valores: , o ;"}})
    return formato, separador


def archivo(contenido: bytes, nombre: str, formato: str) -> Response:
    tipo = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if formato == "xlsx"
        else "text/csv; charset=utf-8"
    )
    respuesta = Response(contenido, mimetype=tipo)
    descarga = f"{PREFIJO_ARCHIVOS}_{nombre}.{formato}"
    respuesta.headers["Content-Disposition"] = f'attachment; filename="{descarga}"'
    return respuesta


# ------------------------------------------------------------------ parámetros de cada informe
def _incluir_inactivos() -> bool:
    return request.args.get("incluir_inactivos") == "1"


def _inventario(zona, ver_costos):
    return exportaciones.inventario(
        db.session,
        categoria_id=categoria_pedida(),
        incluir_inactivos=_incluir_inactivos(),
        ver_costos=ver_costos,
    )


def _movimientos(zona, ver_costos):
    if not puede("movimientos.ver"):
        raise PermisoDenegadoError()
    return exportaciones.movimientos(db.session, historial_filtrado(), zona=zona)


def _ventas(zona, ver_costos):
    if not puede("ventas.ver"):
        raise PermisoDenegadoError()
    return exportaciones.ventas(db.session, ventas_filtradas(), zona=zona, ver_costos=ver_costos)


def _mas_vendidos(zona, ver_costos):
    desde, hasta = periodo_pedido(zona)
    por = request.args.get("por", "unidades")
    if por not in ("unidades", "importe"):
        raise ValidacionError(details={"campos": {"por": "Valores: unidades, importe"}})
    filas = informes.mas_vendidos(
        db.session,
        desde=desde,
        hasta=hasta,
        zona=zona,
        categoria_id=categoria_pedida(),
        limite=entero_de("limite", 100, minimo=1, maximo=1000),
        por=por,
        ver_costos=ver_costos,
    )
    return exportaciones.mas_vendidos(filas, ver_costos=ver_costos)


def _valor_inventario(zona, ver_costos):
    if not ver_costos:
        raise PermisoDenegadoError("El valor del inventario a costo requiere ver costos.")
    return exportaciones.valor_inventario(
        informes.valor_inventario(
            db.session, zona=zona, categoria_id=categoria_pedida(), al=fecha_de("al")
        )
    )


def _productos(zona, ver_costos):
    return exportaciones.productos(
        db.session, incluir_inactivos=_incluir_inactivos(), ver_costos=ver_costos
    )


INFORMES = {
    "inventario": _inventario,
    "movimientos": _movimientos,
    "ventas": _ventas,
    "mas-vendidos": _mas_vendidos,
    "valor-inventario": _valor_inventario,
    "productos": _productos,
}


@bp.get("/exportaciones/<informe>")
@requiere_permiso("informes.exportar")
def exportar(informe: str):
    if informe not in INFORMES:
        raise NoEncontradoError(f"Informe desconocido. Disponibles: {', '.join(INFORMES)}")
    formato, separador = formato_pedido()
    zona = stock.zona_horaria_negocio(db.session)
    titulo, columnas, filas = INFORMES[informe](zona, puede("productos.ver_costos"))
    db.session.rollback()

    if formato == "csv":
        contenido = planillas.a_csv(columnas, filas, separador=separador)
    else:
        generado = exportaciones.hora_local(ahora_utc(), zona)
        filtros = [[k, v] for k, v in request.args.items() if k not in ("formato", "separador")]
        contenido = planillas.a_xlsx(
            columnas,
            filas,
            titulo_hoja=titulo,
            hojas_extra={
                "Información": [
                    ["Informe", titulo],
                    ["Generado", generado],
                    ["Filas", len(filas)],
                    *filtros,
                ]
            },
        )
    ejecutar_transaccion(
        lambda s: auditoria.registrar(
            s,
            "exportacion.generar",
            "informe",
            despues={
                "informe": informe,
                "formato": formato,
                "filas": len(filas),
                "filtros": dict(request.args),
            },
        )
    )
    fecha = datetime.now(zona).strftime("%Y%m%d_%H%M")
    return archivo(contenido, f"{informe}_{fecha}", formato)

"""Exportación de informes (Excel/CSV) e importación de productos.

- Exportar: permiso informes.exportar; las columnas de costos solo con productos.ver_costos.
  Cada exportación queda en la auditoría.
- Importar: permiso importacion.ejecutar (vista previa -> confirmación con el mismo archivo).
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from flask import Response, request
from sqlalchemy import select

from app import precision
from app.api.parametros import entero_de, fecha_de
from app.api.respuestas import ok, paginado, parametros_paginacion
from app.api.v1 import bp
from app.api.v1 import informes as api_informes
from app.api.v1.movimientos import historial_filtrado
from app.api.v1.ventas import ventas_filtradas
from app.errors import NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.marca import PREFIJO_ARCHIVOS
from app.models import Importacion, Producto, Variante
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import auditoria, importacion, informes, planillas, stock
from app.services.imagenes import ArchivoDemasiadoGrandeError
from app.services.planillas import Columna
from app.services.transacciones import ejecutar_transaccion
from app.tiempo import ahora_utc

MAX_FILAS_EXPORTACION = 100_000
INFORMES = ("inventario", "movimientos", "ventas", "mas-vendidos", "valor-inventario", "productos")


# ------------------------------------------------------------------ utilidades
def _hora_local(fecha: datetime | None, zona: ZoneInfo) -> str | None:
    if fecha is None:
        return None
    return fecha.replace(tzinfo=UTC).astimezone(zona).strftime("%Y-%m-%d %H:%M")


def _atributos(valor: dict | None) -> str:
    return "; ".join(f"{k}={v}" for k, v in (valor or {}).items())


def _formato() -> tuple[str, str]:
    formato = request.args.get("formato", "xlsx")
    if formato not in ("xlsx", "csv"):
        raise ValidacionError(details={"campos": {"formato": "Valores: xlsx, csv"}})
    separador = request.args.get("separador", ",")
    if separador not in (",", ";"):
        raise ValidacionError(details={"campos": {"separador": "Valores: , o ;"}})
    return formato, separador


def _limitar(filas: list) -> list:
    if len(filas) > MAX_FILAS_EXPORTACION:
        raise ValidacionError(
            f"El resultado supera {MAX_FILAS_EXPORTACION} filas: acotá el período o los filtros.",
            code="exportacion_demasiado_grande",
        )
    return filas


def _archivo(contenido: bytes, nombre: str, formato: str) -> Response:
    tipo = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if formato == "xlsx"
        else "text/csv; charset=utf-8"
    )
    respuesta = Response(contenido, mimetype=tipo)
    descarga = f"{PREFIJO_ARCHIVOS}_{nombre}.{formato}"
    respuesta.headers["Content-Disposition"] = f'attachment; filename="{descarga}"'
    return respuesta


# ------------------------------------------------------------------ armado de cada informe
def _inventario(zona, ver_costos):
    consulta = informes.consulta_inventario(
        categoria_id=api_informes.categoria_pedida(),
        incluir_inactivos=request.args.get("incluir_inactivos") == "1",
    ).order_by(Producto.nombre, Variante.sku)
    filas = [
        informes.serializar_inventario(f, ver_costos=ver_costos)
        for f in _limitar(db.session.execute(consulta).all())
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
    return "Inventario", columnas, filas


def _movimientos(zona, ver_costos):
    if not puede("movimientos.ver"):
        raise PermisoDenegadoError()
    filas = []
    for f in _limitar(db.session.execute(historial_filtrado()).all()):
        m = stock.serializar_movimiento(f[0], f[1], f[2], f.usuario_nombre)
        filas.append(
            {
                "id": m["id"],
                "fecha": _hora_local(f[0].fecha, zona),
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
    return "Movimientos", columnas, filas


def _ventas(zona, ver_costos):
    if not puede("ventas.ver"):
        raise PermisoDenegadoError()
    registros = _limitar(db.session.execute(ventas_filtradas()).all())
    costos = {}
    if ver_costos and registros:
        from sqlalchemy import func

        from app.models import DetalleVenta

        costos = dict(
            db.session.execute(
                select(
                    DetalleVenta.venta_id,
                    func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad),
                )
                .where(DetalleVenta.venta_id.in_([r[0].id for r in registros]))
                .group_by(DetalleVenta.venta_id)
            ).all()
        )
    filas = []
    for venta, usuario in registros:
        fila = {
            "comprobante": f"V-{venta.numero:08d}",
            "fecha": _hora_local(venta.fecha, zona),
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
    return "Ventas", columnas, filas


def _mas_vendidos(zona, ver_costos):
    desde, hasta = api_informes.periodo_pedido(zona)
    por = request.args.get("por", "unidades")
    if por not in ("unidades", "importe"):
        raise ValidacionError(details={"campos": {"por": "Valores: unidades, importe"}})
    filas = informes.mas_vendidos(
        db.session,
        desde=desde,
        hasta=hasta,
        zona=zona,
        categoria_id=api_informes.categoria_pedida(),
        limite=entero_de("limite", 100, minimo=1, maximo=1000),
        por=por,
        ver_costos=ver_costos,
    )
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
    return "Más vendidos", columnas, filas


def _valor_inventario(zona, ver_costos):
    if not ver_costos:
        raise PermisoDenegadoError("El valor del inventario a costo requiere ver costos.")
    datos = informes.valor_inventario(
        db.session, zona=zona, categoria_id=api_informes.categoria_pedida(), al=fecha_de("al")
    )
    filas = datos["categorias"] + [{"categoria": "TOTAL", **datos["totales"]}]
    columnas = [
        Columna("categoria", "Categoría"),
        Columna("unidades", "Unidades"),
        Columna("valor_costo", "Valor a costo", dinero=True),
        Columna("valor_venta", "Valor a precio de venta", dinero=True),
        Columna("margen_potencial", "Margen potencial", dinero=True),
    ]
    return "Valor del inventario", columnas, filas


def _productos(zona, ver_costos):
    """Catálogo con las mismas columnas que la plantilla de importación."""
    from app.models import Categoria

    consulta = (
        select(Variante, Producto, Categoria.nombre)
        .join(Producto, Producto.id == Variante.producto_id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
        .order_by(Producto.nombre, Variante.sku)
    )
    if request.args.get("incluir_inactivos") != "1":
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
            "atributos": _atributos(v.atributos),
            "stock_minimo": v.stock_minimo,
            "stock_actual": v.stock_actual,
        }
        for v, p, c in _limitar(db.session.execute(consulta).all())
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
    return "Productos", columnas, filas


ARMADORES = {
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
    if informe not in ARMADORES:
        raise NoEncontradoError(f"Informe desconocido. Disponibles: {', '.join(INFORMES)}")
    formato, separador = _formato()
    zona = stock.zona_horaria_negocio(db.session)
    titulo, columnas, filas = ARMADORES[informe](zona, puede("productos.ver_costos"))
    db.session.rollback()

    if formato == "csv":
        contenido = planillas.a_csv(columnas, filas, separador=separador)
    else:
        generado = _hora_local(ahora_utc(), zona)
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
    return _archivo(contenido, f"{informe}_{fecha}", formato)


# ------------------------------------------------------------------ importación
def _bandera(nombre: str) -> bool:
    return (request.form.get(nombre) or "").lower() in ("1", "true", "si", "sí", "on")


def _archivo_subido() -> tuple[bytes, str]:
    archivo = request.files.get("archivo")
    if archivo is None or not archivo.filename:
        raise ValidacionError(details={"campos": {"archivo": ["Adjuntá un archivo .xlsx o .csv."]}})
    from flask import current_app

    limite = current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    contenido = archivo.read(limite + 1)
    if len(contenido) > limite:
        raise ArchivoDemasiadoGrandeError(
            f"El archivo supera {current_app.config['MAX_UPLOAD_MB']} MB."
        )
    return contenido, archivo.filename


@bp.get("/importaciones/plantilla")
@requiere_permiso("importacion.ejecutar")
def importaciones_plantilla():
    formato, separador = _formato()
    columnas = [Columna(c, c) for c, _, _ in importacion.COLUMNAS]
    if formato == "csv":
        return _archivo(
            planillas.a_csv(columnas, [], separador=separador), "plantilla_productos", "csv"
        )
    instrucciones = (
        [["Columna", "Obligatoria", "Descripción"]]
        + [
            [c, "sí" if obligatoria else "no", descripcion]
            for c, obligatoria, descripcion in importacion.COLUMNAS
        ]
        + [
            [],
            ["La importación solo crea productos nuevos: nunca modifica productos existentes."],
            [
                "Filas con el mismo nombre forman un producto con variantes "
                "(cada una con atributos distintos)."
            ],
        ]
    )
    contenido = planillas.a_xlsx(
        columnas, [], titulo_hoja="Productos", hojas_extra={"Instrucciones": instrucciones}
    )
    return _archivo(contenido, "plantilla_productos", "xlsx")


@bp.post("/importaciones")
@requiere_permiso("importacion.ejecutar")
def importaciones_previsualizar():
    contenido, nombre = _archivo_subido()
    tabla = planillas.leer(contenido, nombre)
    crear_categorias = _bandera("crear_categorias")
    hash_archivo = importacion.huella(contenido)
    db.session.rollback()

    def _tx(session):
        resultado = importacion.validar(session, tabla, crear_categorias=crear_categorias)
        registro = importacion.registrar_previsualizacion(
            session,
            nombre_archivo=nombre,
            hash_archivo=hash_archivo,
            resultado=resultado,
            usuario_id=usuario_actual_id(),
        )
        return registro, resultado.resumen(), importacion.ya_importado(session, hash_archivo)

    registro, resumen, repetido = ejecutar_transaccion(_tx)
    return ok(
        {
            "importacion": importacion.serializar(registro),
            "crear_categorias": crear_categorias,
            "archivo_ya_importado": repetido,
            **resumen,
        },
        201,
    )


@bp.post("/importaciones/<int:importacion_id>/confirmar")
@requiere_permiso("importacion.ejecutar")
def importaciones_confirmar(importacion_id: int):
    contenido, nombre = _archivo_subido()
    tabla = planillas.leer(contenido, nombre)
    hash_archivo = importacion.huella(contenido)
    crear_categorias, omitir = _bandera("crear_categorias"), _bandera("omitir_filas_con_error")
    db.session.rollback()
    registro, resultado = ejecutar_transaccion(
        lambda s: importacion.confirmar(
            s,
            importacion_id,
            tabla,
            hash_archivo,
            crear_categorias=crear_categorias,
            omitir_filas_con_error=omitir,
            usuario_id=usuario_actual_id(),
        )
    )
    return ok({"importacion": importacion.serializar(registro), **resultado})


@bp.post("/importaciones/<int:importacion_id>/descartar")
@requiere_permiso("importacion.ejecutar")
def importaciones_descartar(importacion_id: int):
    db.session.rollback()
    registro = ejecutar_transaccion(
        lambda s: importacion.descartar(s, importacion_id, usuario_id=usuario_actual_id())
    )
    return ok(importacion.serializar(registro))


@bp.get("/importaciones")
@requiere_permiso("importacion.ejecutar")
def importaciones_listar():
    consulta = select(Importacion).order_by(Importacion.id.desc())
    return paginado(db.session, consulta, parametros_paginacion(), importacion.serializar)


@bp.get("/importaciones/<int:importacion_id>")
@requiere_permiso("importacion.ejecutar")
def importaciones_detalle(importacion_id: int):
    registro = db.session.get(Importacion, importacion_id)
    if registro is None:
        raise NoEncontradoError("La importación no existe.")
    return ok({**importacion.serializar(registro), "detalle": registro.errores})

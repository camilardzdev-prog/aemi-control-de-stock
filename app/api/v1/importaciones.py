"""Importación de productos desde una planilla.

Requiere importacion.ejecutar. Primero se previsualiza y después se confirma con el mismo archivo.
"""

from __future__ import annotations

from flask import current_app, request

from app.api.respuestas import ok, paginado, parametros_paginacion
from app.api.v1 import bp
from app.api.v1.exportaciones import archivo, formato_pedido
from app.errors import NoEncontradoError, ValidacionError
from app.extensions import db
from app.models import Importacion
from app.security.contexto import usuario_actual_id
from app.security.permisos import requiere_permiso
from app.services import importacion, planillas
from app.services.imagenes import ArchivoDemasiadoGrandeError
from app.services.planillas import Columna
from app.services.transacciones import ejecutar_transaccion


def _bandera(nombre: str) -> bool:
    return (request.form.get(nombre) or "").lower() in ("1", "true", "si", "sí", "on")


def _archivo_subido() -> tuple[bytes, str]:
    subido = request.files.get("archivo")
    if subido is None or not subido.filename:
        raise ValidacionError(details={"campos": {"archivo": ["Adjuntá un archivo .xlsx o .csv."]}})
    limite = current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    contenido = subido.read(limite + 1)
    if len(contenido) > limite:
        raise ArchivoDemasiadoGrandeError(
            f"El archivo supera {current_app.config['MAX_UPLOAD_MB']} MB."
        )
    return contenido, subido.filename


@bp.get("/importaciones/plantilla")
@requiere_permiso("importacion.ejecutar")
def importaciones_plantilla():
    formato, separador = formato_pedido()
    columnas = [Columna(c, c) for c, _, _ in importacion.COLUMNAS]
    if formato == "csv":
        return archivo(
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
            [
                "La importación solo crea productos nuevos: nunca modifica productos existentes "
                "ni su stock. El catálogo exportado se puede volver a subir sin editarlo."
            ],
            [
                "Filas con el mismo nombre forman un producto con variantes "
                "(cada una con atributos distintos)."
            ],
        ]
    )
    contenido = planillas.a_xlsx(
        columnas, [], titulo_hoja="Productos", hojas_extra={"Instrucciones": instrucciones}
    )
    return archivo(contenido, "plantilla_productos", "xlsx")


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
    return paginado(
        db.session, importacion.consulta(), parametros_paginacion(), importacion.serializar
    )


@bp.get("/importaciones/<int:importacion_id>")
@requiere_permiso("importacion.ejecutar")
def importaciones_detalle(importacion_id: int):
    registro = db.session.get(Importacion, importacion_id)
    if registro is None:
        raise NoEncontradoError("La importación no existe.")
    return ok({**importacion.serializar(registro), "detalle": registro.errores})

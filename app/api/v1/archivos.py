"""Archivos subidos. Siempre con sesión; las fotos de productos exigen además productos.ver.

No se sirven desde /static: viven en instance/uploads/ y pasan por el control de acceso.
"""

from __future__ import annotations

from flask import Response, send_file

from app.api.v1 import bp
from app.security.permisos import requiere_permiso
from app.services import imagenes


def _enviar(nombre: str, carpeta: str) -> Response:
    ruta = imagenes.ruta_segura(nombre, carpeta)
    respuesta = send_file(ruta, mimetype="image/webp", conditional=True, max_age=3600)
    # Caché solo en el navegador del usuario (nunca en proxies compartidos).
    respuesta.headers["Cache-Control"] = "private, max-age=3600"
    return respuesta


@bp.get("/archivos/productos/<nombre>")
@requiere_permiso("productos.ver")
def archivos_producto(nombre: str):
    return _enviar(nombre, "productos")


@bp.get("/archivos/negocio/<nombre>")
def archivos_negocio(nombre: str):
    """Logo del negocio: lo ve cualquier usuario con sesión, porque encabeza el menú."""
    return _enviar(nombre, "negocio")

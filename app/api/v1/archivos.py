"""Archivos subidos (imágenes de productos): solo con sesión y permiso productos.ver.

No se sirven desde /static: viven en instance/uploads/ y pasan por el control de acceso.
"""

from __future__ import annotations

from flask import send_file

from app.api.v1 import bp
from app.security.permisos import requiere_permiso
from app.services import imagenes


@bp.get("/archivos/productos/<nombre>")
@requiere_permiso("productos.ver")
def archivos_producto(nombre: str):
    ruta = imagenes.ruta_segura(nombre)
    respuesta = send_file(ruta, mimetype="image/webp", conditional=True, max_age=3600)
    # Caché solo en el navegador del usuario (nunca en proxies compartidos).
    respuesta.headers["Cache-Control"] = "private, max-age=3600"
    return respuesta

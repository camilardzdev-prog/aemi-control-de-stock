"""Archivos estáticos con caché de un año y versión en la URL (``/static/v/<version>/...``).

La versión es un resumen del contenido de ``static``: al actualizar el sistema cambian las URL y
nadie tiene que borrar la caché. Los módulos JavaScript la heredan por sus rutas relativas.
Una versión vieja (pestaña abierta desde antes) se sirve igual, pero sin caché larga.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from flask import Flask, current_app, send_from_directory, url_for

UN_ANIO = 365 * 24 * 60 * 60
LARGO_VERSION = 12


def calcular_version(carpeta: str | Path) -> str:
    """Resumen estable del contenido de la carpeta (rutas y bytes de cada archivo)."""
    raiz = Path(carpeta)
    resumen = hashlib.sha256()
    for archivo in sorted(p for p in raiz.rglob("*") if p.is_file()):
        resumen.update(archivo.relative_to(raiz).as_posix().encode("utf-8"))
        resumen.update(b"\0")
        resumen.update(archivo.read_bytes())
        resumen.update(b"\0")
    return resumen.hexdigest()[:LARGO_VERSION]


def version_actual() -> str:
    app = current_app
    # En desarrollo se recalcula en cada página: un cambio en un .js se ve al recargar.
    if app.config.get("APP_ENV") == "development":
        return calcular_version(app.static_folder)
    return app.extensions["estaticos_version"]


def estatico(archivo: str) -> str:
    """URL versionada de un archivo de ``static`` (para usar en las plantillas)."""
    return url_for("estatico_versionado", version=version_actual(), archivo=archivo)


def registrar(app: Flask) -> None:
    app.extensions["estaticos_version"] = calcular_version(app.static_folder)
    app.add_template_global(estatico, "estatico")

    @app.get("/static/v/<version>/<path:archivo>", endpoint="estatico_versionado")
    def _servir(version: str, archivo: str):
        vigente = version == version_actual()
        # send_from_directory rechaza rutas que salgan de la carpeta (../).
        respuesta = send_from_directory(
            app.static_folder, archivo, max_age=UN_ANIO if vigente else 0
        )
        if vigente:
            respuesta.cache_control.immutable = True
            respuesta.cache_control.public = True
        else:
            respuesta.cache_control.no_cache = True
        return respuesta

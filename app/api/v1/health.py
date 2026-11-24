"""Chequeo de salud. Público, pero no revela versión, host ni detalles de error."""

from flask import jsonify

from app.api.v1 import bp
from app.services import salud


@bp.get("/health")
def health():
    db_ok = salud.base_de_datos_disponible()
    cuerpo = {
        "status": "ok" if db_ok else "degradado",
        "database": "ok" if db_ok else "no_disponible",
    }
    return jsonify(cuerpo), 200 if db_ok else 503

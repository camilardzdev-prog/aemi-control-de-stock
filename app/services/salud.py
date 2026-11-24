"""Chequeos de salud del sistema."""

from __future__ import annotations

from flask import current_app
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db


def base_de_datos_disponible() -> bool:
    """True si MySQL responde. No propaga detalles del error al cliente."""
    try:
        with db.engine.connect() as conexion:
            conexion.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        # El mensaje de PyMySQL no incluye la contraseña; igual pasa por el filtro de redacción.
        current_app.logger.warning("Base de datos no disponible: %s", exc.__class__.__name__)
        return False

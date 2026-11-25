"""API REST v1. Todas las rutas devuelven JSON."""

from flask import Blueprint

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")

from app.api.v1 import (  # noqa: E402,F401  (registra las rutas)
    administracion,
    archivos,
    auth,
    categorias,
    compras,
    health,
    informes,
    mayorista,
    movimientos,
    planillas,
    productos,
    usuarios,
    ventas,
)

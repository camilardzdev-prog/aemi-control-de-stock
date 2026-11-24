"""Páginas HTML (armazones que consumen la API). Requieren sesión desde la Etapa 4."""

from flask import Blueprint

bp = Blueprint("pages", __name__)

from app.pages import routes  # noqa: E402,F401

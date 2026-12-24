"""Cargas de stock y ventas en un navegador real, con su propia base: los guiones de GUIONES
registran operaciones, que cambiarían los totales que espera test_interfaz_db.py."""

from __future__ import annotations

from tests.mysql.test_interfaz_db import correr_guiones, preparar_negocio
from tests.mysql.test_navegador_db import pytestmark  # noqa: F401

GUIONES = ("borrador", "cantidades", "descuentos", "catalogo", "conteo")


def test_operaciones(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte):
    app, emails = preparar_negocio(url_base_temporal, monkeypatch, secret_fuerte)
    correr_guiones(app, emails, GUIONES)

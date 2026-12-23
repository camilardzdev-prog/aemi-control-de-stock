"""Variaciones entre períodos (sin base de datos)."""

from __future__ import annotations

from decimal import Decimal

from app.services.informes import variacion_porcentual


def test_variacion_porcentual():
    assert variacion_porcentual(Decimal("150"), Decimal("100")) == Decimal("50.0")
    assert variacion_porcentual(80, 100) == Decimal("-20.0")
    assert variacion_porcentual(10, 0) is None

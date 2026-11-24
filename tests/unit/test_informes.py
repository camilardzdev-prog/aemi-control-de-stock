"""Agrupamiento por fecha local y variaciones (sin base de datos)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.informes import clave_grupo, variacion_porcentual

BUENOS_AIRES = ZoneInfo("America/Argentina/Buenos_Aires")


def test_venta_de_la_noche_cae_en_su_dia_local():
    # 02:30 UTC del 24 = 23:30 del 23 en Buenos Aires (UTC-3)
    assert clave_grupo(datetime(2026, 11, 24, 2, 30), BUENOS_AIRES, "dia") == "2026-11-23"
    assert clave_grupo(datetime(2026, 12, 1, 2, 59), BUENOS_AIRES, "mes") == "2026-11"
    assert clave_grupo(datetime(2026, 12, 1, 3, 0), BUENOS_AIRES, "mes") == "2026-12"


def test_zona_con_horario_de_verano():
    madrid = ZoneInfo("Europe/Madrid")
    assert clave_grupo(datetime(2026, 7, 1, 22, 30), madrid, "dia") == "2026-07-02"  # UTC+2
    assert clave_grupo(datetime(2026, 1, 1, 22, 30), madrid, "dia") == "2026-01-01"  # UTC+1


def test_variacion_porcentual():
    assert variacion_porcentual(Decimal("150"), Decimal("100")) == Decimal("50.0")
    assert variacion_porcentual(80, 100) == Decimal("-20.0")
    assert variacion_porcentual(10, 0) is None

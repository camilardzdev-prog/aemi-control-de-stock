"""Las plantillas de permisos MySQL deben respetar el mínimo privilegio y cubrir todas las tablas."""

from __future__ import annotations

import re
from pathlib import Path

import app.models  # noqa: F401
from app.extensions import db

RAIZ = Path(__file__).resolve().parents[2]
PASO1 = (RAIZ / "sql" / "grants.sql.template").read_text(encoding="utf-8")
PASO2 = (RAIZ / "sql" / "grants_app.sql.template").read_text(encoding="utf-8")

GRANT_TABLA = re.compile(r"^GRANT\s+(.+?)\s+ON\s+`__DB_NAME__`\.`(\w+)`\s+TO\s+'stock_app'", re.M)


def _permisos_app() -> dict[str, set[str]]:
    permisos: dict[str, set[str]] = {}
    for privs, tabla in GRANT_TABLA.findall(PASO2):
        permisos.setdefault(tabla, set()).update(p.strip().upper() for p in privs.split(","))
    return permisos


def test_cada_tabla_tiene_permisos_para_la_app():
    tablas = set(db.metadata.tables) | {"alembic_version"}
    assert set(_permisos_app()) == tablas


def test_historial_inmutable_solo_select_insert():
    permisos = _permisos_app()
    for tabla in (
        "movimientos_stock",
        "auditoria",
        "detalle_ventas",
        "detalle_compras",
        "detalle_pedidos",
        "imputaciones",
    ):
        assert permisos[tabla] == {"SELECT", "INSERT"}, tabla


def test_delete_solo_donde_corresponde():
    con_delete = {t for t, p in _permisos_app().items() if "DELETE" in p}
    assert con_delete == {"producto_proveedor", "idempotencia", "precios_lista"}


def test_app_nunca_recibe_privilegios_de_esquema():
    prohibidos = {"DROP", "ALTER", "CREATE", "INDEX", "TRIGGER", "ALL", "ALL PRIVILEGES", "GRANT"}
    for tabla, permisos in _permisos_app().items():
        assert not permisos & prohibidos, tabla
    # El paso 1 no le otorga nada a stock_app sobre la base completa.
    assert not re.search(r"GRANT[^;]+TO\s+'stock_app'", PASO1)


def test_plantillas_sin_contrasenas_reales():
    for texto in (PASO1, PASO2):
        for password in re.findall(r"IDENTIFIED BY '([^']*)'", texto):
            assert re.fullmatch(r"__[A-Z_]+__", password), password

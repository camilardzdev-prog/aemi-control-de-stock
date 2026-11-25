"""Migración 0002 (roles adicionales): sube y baja sin tocar datos, y no baja si algún
usuario tiene un rol nuevo (nunca cambia el rol de nadie por su cuenta)."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import PROJECT_ROOT
from tests.mysql.ayudantes import preparar_cuentas

pytestmark = pytest.mark.mysql


def _cfg(url):
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes["configurar_logging"] = False
    cfg.attributes["url"] = url
    return cfg


def _enum(engine) -> str:
    with engine.connect() as c:
        return c.execute(
            text(
                "SELECT COLUMN_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'usuarios' AND COLUMN_NAME = 'rol'"
            )
        ).scalar()


def test_sube_y_baja_conservando_usuarios(url_base_temporal, entorno_limpio):
    cuentas = preparar_cuentas(
        url_base_temporal,
        password_admin="frase segura del responsable 2026",
        password_empleado="caja registradora segura 2026",
    )
    engine = create_engine(url_base_temporal, isolation_level="AUTOCOMMIT")
    try:
        assert _enum(engine) == "enum('admin','empleado','caja','deposito','auditor')"
        with engine.connect() as c:
            c.execute(
                text("UPDATE usuarios SET rol='auditor' WHERE id=:i"), {"i": cuentas["empleado"]}
            )
        with pytest.raises(RuntimeError, match="caja, deposito o auditor"):
            command.downgrade(_cfg(url_base_temporal), "0001")
        assert _enum(engine).startswith("enum('admin','empleado','caja'")  # no cambió nada

        with engine.connect() as c:
            c.execute(
                text("UPDATE usuarios SET rol='empleado' WHERE id=:i"), {"i": cuentas["empleado"]}
            )
        command.downgrade(_cfg(url_base_temporal), "0001")
        assert _enum(engine) == "enum('admin','empleado')"
        command.upgrade(_cfg(url_base_temporal), "head")
        assert _enum(engine).endswith("'auditor')")
        with engine.connect() as c:
            roles = dict(c.execute(text("SELECT email, rol FROM usuarios")).all())
        assert roles == {"admin@example.com": "admin", "empleado@example.com": "empleado"}
    finally:
        engine.dispose()

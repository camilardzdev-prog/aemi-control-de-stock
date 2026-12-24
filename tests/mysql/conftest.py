"""Infraestructura común para tests contra un MySQL 8 de PRUEBA.

Se usan SOLO si están definidas (en el entorno o en instance/.env, nunca en código):
    STOCK_TEST_DB_USER, STOCK_TEST_DB_PASSWORD, STOCK_TEST_DB_HOST (opc.), STOCK_TEST_DB_PORT (opc.)
La cuenta necesita privilegios solo sobre las bases `aemicode_stock_test_%`
(ver devtools/cuenta_tests.sql.template). Cada módulo recibe una base temporal propia,
con la migración real aplicada, que se elimina al terminar.
"""

from __future__ import annotations

import os
import secrets
from contextlib import contextmanager

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.config import PROJECT_ROOT, load_env_file, resolve_instance_path

load_env_file(resolve_instance_path())
MYSQL_CONFIGURADO = bool(os.environ.get("STOCK_TEST_DB_USER"))


def url_test(base: str | None = None) -> URL:
    return URL.create(
        "mysql+pymysql",
        username=os.environ["STOCK_TEST_DB_USER"],
        password=os.environ.get("STOCK_TEST_DB_PASSWORD") or None,
        host=os.environ.get("STOCK_TEST_DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("STOCK_TEST_DB_PORT", "3306")),
        database=base,
        query={"charset": "utf8mb4"},
    )


@contextmanager
def base_temporal():
    """Crea `aemicode_stock_test_<aleatorio>`, aplica la migración y la borra al final."""
    if not MYSQL_CONFIGURADO:
        pytest.skip("STOCK_TEST_DB_USER no definida: tests MySQL omitidos")
    nombre = f"aemicode_stock_test_{secrets.token_hex(4)}"
    admin = create_engine(url_test(), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE `{nombre}` CHARACTER SET utf8mb4"))
    url = url_test(nombre)
    try:
        cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
        cfg.attributes["configurar_logging"] = False
        cfg.attributes["url"] = url
        command.upgrade(cfg, "head")
        yield url
    finally:
        with admin.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS `{nombre}`"))
        admin.dispose()


@pytest.fixture(scope="module")
def url_base_temporal():
    with base_temporal() as url:
        yield url


@pytest.fixture(scope="module")
def url_otra_base():
    """Una segunda instalación, independiente de la primera."""
    with base_temporal() as url:
        yield url

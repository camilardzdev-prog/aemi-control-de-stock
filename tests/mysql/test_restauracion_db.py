"""Prueba de ida y vuelta. Solo usa dos bases efímeras de la cuenta STOCK_TEST_DB."""

import secrets
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from app.services import conciliacion, esquema, respaldo
from tests.mysql.test_integridad_db import (  # noqa: F401
    CHECK_VIOLADO,
    SIGNAL_TRIGGER,
    _codigo,
    _mov,
    _stock,
    base,
    engine,
)
from tests.unit.test_esquema import TRIGGERS_ESPERADOS

pytestmark = pytest.mark.mysql


def _reglas(motor):
    with motor.connect() as c:
        return set(
            c.execute(
                text(
                    "SELECT TABLE_NAME, CONSTRAINT_NAME, CONSTRAINT_TYPE, ENFORCED "
                    "FROM information_schema.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = DATABASE()"
                )
            ).all()
        )


def test_restaurar_volcado_mysql(engine, base, tmp_path, monkeypatch, app):  # noqa: F811
    url = engine.url
    assert url.database.startswith("aemicode_stock_test_")
    try:
        dump = Path(respaldo.ubicar_mysqldump())
    except respaldo.RespaldoError:
        pytest.skip("Falta mysqldump")
    cliente = dump.with_name("mysql" + dump.suffix)
    if not cliente.is_file():
        pytest.skip("Falta el cliente mysql junto a mysqldump")

    with engine.begin() as c:
        _mov(c, "stock_inicial", 1, 10, 0)
        version = c.scalar(text("SELECT version_num FROM alembic_version"))
    for nombre, valor in {
        "DB_NAME": url.database,
        "DB_BACKUP_USER": url.username,
        "DB_BACKUP_PASSWORD": url.password or "",
        "DB_HOST": url.host,
        "DB_PORT": str(url.port),
    }.items():
        monkeypatch.setenv(nombre, valor)
    with app.app_context():
        sql = respaldo.crear(str(tmp_path))

    destino = "aemicode_stock_test_" + secrets.token_hex(8)
    with engine.begin() as c:
        c.execute(text(f"CREATE DATABASE `{destino}` CHARACTER SET utf8mb4"))
    copia = create_engine(url.set(database=destino))
    try:
        opciones = tmp_path / "cliente.cnf"
        try:
            opciones.write_text(
                "[client]\npassword=" + respaldo._citar(url.password or "") + "\n",
                encoding="utf-8",
            )
            with sql.open("rb") as flujo:
                subprocess.run(  # noqa: S603
                    [
                        str(cliente),
                        f"--defaults-file={opciones}",
                        "-h",
                        url.host,
                        "-P",
                        str(url.port),
                        "-u",
                        url.username,
                        destino,
                    ],
                    stdin=flujo,
                    check=True,
                    timeout=90,
                )
        finally:
            opciones.unlink(missing_ok=True)
        assert set(inspect(copia).get_table_names()) == respaldo.TABLAS_ESPERADAS
        assert _stock(copia) == 10
        with copia.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == version
            assert set(c.scalars(text("SHOW TRIGGERS"))) == TRIGGERS_ESPERADOS
            assert c.scalar(text("SELECT COUNT(*) FROM movimientos_stock")) == 1
            assert not any(conciliacion.verificar(c).values())
            assert esquema.tablas_faltantes(c) == []
            assert esquema.diferencias_de_triggers(esquema.triggers_visibles(c)) == []
        assert _reglas(copia) == _reglas(engine)  # CHECK, claves foráneas y únicas

        # La base restaurada sigue trabajando: mueve el stock y protege el historial.
        with copia.begin() as c:
            _mov(c, "ajuste_negativo", -1, 4, 10)
        assert _stock(copia) == 6 and _stock(engine) == 10
        for sql, codigo in (
            ("UPDATE movimientos_stock SET cantidad = 99", SIGNAL_TRIGGER),
            ("DELETE FROM movimientos_stock", SIGNAL_TRIGGER),
            ("UPDATE variantes SET stock_actual = 500", SIGNAL_TRIGGER),
            ("UPDATE variantes SET precio_venta = -1", CHECK_VIOLADO),
        ):
            with pytest.raises(DBAPIError) as exc, copia.begin() as c:
                c.execute(text(sql))
            assert _codigo(exc) == codigo, sql
        assert _stock(copia) == 6
        with copia.connect() as c:
            assert not any(conciliacion.verificar(c).values())
    finally:
        copia.dispose()
        with engine.begin() as c:
            c.execute(text(f"DROP DATABASE `{destino}`"))

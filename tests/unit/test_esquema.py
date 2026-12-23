"""Verificación OFFLINE del esquema: las migraciones (hasta head) generan SQL coherente con
los modelos.

No se conecta a MySQL. La verificación contra un servidor real está en tests/mysql/.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.extensions import db
from app.services import esquema, verificacion

RAIZ = Path(__file__).resolve().parents[2]

TABLAS_ESPERADAS = {
    "usuarios",
    "categorias",
    "productos",
    "variantes",
    "proveedores",
    "producto_proveedor",
    "compras",
    "detalle_compras",
    "ventas",
    "detalle_ventas",
    "movimientos_stock",
    "auditoria",
    "configuracion",
    "secuencias",
    "idempotencia",
    "importaciones",
    # Operativa mayorista (0003)
    "clientes",
    "listas_precios",
    "precios_lista",
    "presentaciones",
    "pedidos",
    "detalle_pedidos",
    "cobros",
    "imputaciones",
}

TRIGGERS_ESPERADOS = {
    "trg_movimientos_stock_bu",
    "trg_movimientos_stock_bd",
    "trg_auditoria_bu",
    "trg_auditoria_bd",
    "trg_detalle_ventas_bu",
    "trg_detalle_ventas_bd",
    "trg_detalle_compras_bu",
    "trg_detalle_compras_bd",
    "trg_ventas_bd",
    "trg_compras_bd",
    "trg_ventas_bu",
    "trg_compras_bu",
    "trg_variantes_bi",
    "trg_variantes_bu",
    "trg_movimientos_stock_bi",
    "trg_movimientos_stock_ai",
    # 0003
    "trg_detalle_pedidos_bu",
    "trg_detalle_pedidos_bd",
    "trg_imputaciones_bu",
    "trg_imputaciones_bd",
    "trg_pedidos_bd",
    "trg_pedidos_bu",
    "trg_cobros_bd",
    "trg_cobros_bu",
}


@pytest.fixture(scope="module")
def sql_migracion() -> str:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.attributes["configurar_logging"] = False
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    return buffer.getvalue()


def _bloque_create_table(sql: str, tabla: str) -> str:
    m = re.search(rf"CREATE TABLE {tabla} \((.*?)\n\)[^;]*;", sql, re.S)
    assert m, f"no se encontró CREATE TABLE {tabla}"
    return m.group(1)


def test_metadata_contiene_todas_las_tablas():
    assert set(db.metadata.tables) == TABLAS_ESPERADAS


def test_ddl_de_modelos_compila_para_mysql():
    for tabla in db.metadata.sorted_tables:
        ddl = str(CreateTable(tabla).compile(dialect=mysql.dialect()))
        assert "ENGINE=InnoDB" in ddl and "CHARSET=utf8mb4" in ddl, tabla.name


def test_migracion_crea_cada_tabla_con_las_columnas_del_modelo(sql_migracion):
    for nombre, tabla in db.metadata.tables.items():
        bloque = _bloque_create_table(sql_migracion, nombre)
        for columna in tabla.columns:
            creada = re.search(rf"^\s*{columna.name} ", bloque, re.M)
            agregada = f"ALTER TABLE {nombre} ADD COLUMN {columna.name} " in sql_migracion
            assert creada or agregada, f"{nombre}.{columna.name}"


def test_migracion_incluye_checks_e_indices_del_modelo(sql_migracion):
    for tabla in db.metadata.tables.values():
        for restriccion in tabla.constraints:
            nombre = getattr(restriccion, "name", None)
            if restriccion.__class__.__name__ == "CheckConstraint":
                assert f"CONSTRAINT {nombre} CHECK" in sql_migracion, nombre
            if restriccion.__class__.__name__ in {"UniqueConstraint", "ForeignKeyConstraint"}:
                assert f"CONSTRAINT {nombre} " in sql_migracion, nombre
        for indice in tabla.indexes:
            assert f"INDEX {indice.name} ON {tabla.name}" in sql_migracion, indice.name
    assert "CREATE FULLTEXT INDEX ft_productos_nombre_descripcion" in sql_migracion


def test_sin_borrado_en_cascada(sql_migracion):
    assert "CASCADE" not in sql_migracion.upper()
    assert "SET NULL" not in sql_migracion.upper()


def test_triggers_de_integridad(sql_migracion):
    creados = set(re.findall(r"CREATE TRIGGER (\w+)", sql_migracion))
    assert creados == TRIGGERS_ESPERADOS
    # Lo que controlan los respaldos y `flask stock verificar` es lo que crean las migraciones.
    definidos = {
        m[0]: (m[3], m[1], m[2])
        for m in re.findall(
            r"CREATE TRIGGER (\w+) (BEFORE|AFTER) (INSERT|UPDATE|DELETE) ON (\w+)", sql_migracion
        )
    }
    assert definidos == esquema.TRIGGERS
    assert TABLAS_ESPERADAS | {"alembic_version"} == esquema.TABLAS
    # El stock solo cambia por el trigger AFTER INSERT de movimientos.
    assert re.search(
        r"trg_movimientos_stock_ai AFTER INSERT ON movimientos_stock FOR EACH ROW "
        r"UPDATE variantes SET stock_actual = NEW.stock_posterior",
        sql_migracion,
    )


def test_mensajes_de_signal_respetan_limite_de_mysql(sql_migracion):
    for mensaje in re.findall(r"MESSAGE_TEXT = '([^']*)'", sql_migracion):
        assert len(mensaje) <= 128, mensaje


def test_secuencias_base(sql_migracion):
    assert re.search(r"INSERT INTO secuencias .*'venta', 0", sql_migracion)
    assert re.search(r"INSERT INTO secuencias .*'compra', 0", sql_migracion)
    assert re.search(r"INSERT INTO secuencias .*'pedido', 0", sql_migracion)
    assert re.search(r"INSERT INTO secuencias .*'cobro', 0", sql_migracion)


def test_migracion_no_contiene_datos_de_prueba(sql_migracion):
    inserts = re.findall(r"INSERT INTO (\w+)", sql_migracion)
    assert set(inserts) <= {"secuencias", "alembic_version"}


@pytest.mark.parametrize(
    ("faltantes", "verificado"),
    [(["cobros: falta SELECT", "ventas: falta INSERT"], False), (["ventas: falta INSERT"], True)],
)
def test_una_tabla_oculta_por_permisos_no_se_da_por_inexistente(monkeypatch, faltantes, verificado):
    monkeypatch.setattr(esquema, "tablas_faltantes", lambda _conexion: ["cobros"])
    chequeo = verificacion._chequear_tablas(None, faltantes)
    assert not chequeo.ok and chequeo.verificado is verificado and "cobros" in chequeo.detalle


@pytest.mark.parametrize("atributos", [{}, {"connection": object()}])
def test_una_prueba_sin_base_propia_no_migra_la_instalacion(monkeypatch, atributos):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *_a, **_k: pytest.fail("se conectó"))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.attributes.update(configurar_logging=False, **atributos)
    with pytest.raises(SystemExit, match="No se tocó la base"):
        command.upgrade(cfg, "head")

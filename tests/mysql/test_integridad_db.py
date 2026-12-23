"""Integridad garantizada por MySQL (CHECK + triggers). Requiere un servidor MySQL 8 de PRUEBA.

Ver tests/mysql/conftest.py: se omite si no hay cuenta de pruebas configurada.
NUNCA apuntar a un servidor con datos de un negocio.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.config import engine_options
from app.services import conciliacion
from tests.mysql.ayudantes import esperar_bloqueo

pytestmark = pytest.mark.mysql


@pytest.fixture(scope="module")
def engine(url_base_temporal):
    # Mismo nivel de aislamiento y sql_mode que la aplicación.
    eng = create_engine(
        url_base_temporal,
        isolation_level="READ COMMITTED",
        connect_args=engine_options()["connect_args"],
    )
    yield eng
    eng.dispose()


def _err(exc: pytest.ExceptionInfo) -> str:
    return str(exc.value.orig) if hasattr(exc.value, "orig") else str(exc.value)


def _codigo(exc: pytest.ExceptionInfo) -> int:
    return exc.value.orig.args[0]


# Códigos de MySQL
CHECK_VIOLADO = 3819
CLAVE_DUPLICADA = 1062
SIGNAL_TRIGGER = 1644


@pytest.fixture(scope="module")
def base(engine):
    """Usuario, producto y variante mínimos (datos de PRUEBA, solo en la base temporal)."""
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO usuarios (nombre, email, password_hash, rol) "
                "VALUES ('Tester', 'tester@example.com', 'x', 'admin')"
            )
        )
        c.execute(text("INSERT INTO productos (nombre) VALUES ('Producto de prueba')"))
        c.execute(
            text(
                "INSERT INTO variantes (producto_id, sku, precio_compra, precio_venta) "
                "VALUES (1, 'SKU-TEST-1', 100, 150)"
            )
        )
    return {"usuario": 1, "variante": 1}


def _mov(c, tipo, signo, cantidad, anterior, clave=None, variante=1):
    c.execute(
        text(
            "INSERT INTO movimientos_stock (variante_id, usuario_id, tipo, signo, cantidad, "
            "stock_anterior, stock_posterior, motivo, clave_idempotencia) "
            "VALUES (:v, 1, :t, :s, :q, :a, :p, 'prueba', :k)"
        ),
        {
            "v": variante,
            "t": tipo,
            "s": signo,
            "q": cantidad,
            "a": anterior,
            "p": anterior + signo * cantidad,
            "k": clave or str(uuid.uuid4()),
        },
    )


def _stock(engine, variante=1):
    with engine.connect() as c:
        return c.execute(
            text("SELECT stock_actual FROM variantes WHERE id=:v"), {"v": variante}
        ).scalar()


def test_variante_nace_con_stock_cero(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO variantes (producto_id, sku, precio_compra, precio_venta, stock_actual) "
                "VALUES (1, 'SKU-X', 1, 1, 5)"
            )
        )
    assert "STOCK_SIN_MOVIMIENTO" in _err(exc)


def test_movimiento_actualiza_stock_via_trigger(engine, base):
    with engine.begin() as c:
        _mov(c, "stock_inicial", 1, 10, 0)
    assert _stock(engine) == 10


def test_update_directo_de_stock_rechazado(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(text("UPDATE variantes SET stock_actual = 999 WHERE id = 1"))
    assert "STOCK_SIN_MOVIMIENTO" in _err(exc)
    assert _stock(engine) == 10


def test_editar_precio_no_afecta_stock(engine, base):
    with engine.begin() as c:
        c.execute(text("UPDATE variantes SET precio_venta = 175 WHERE id = 1"))
    assert _stock(engine) == 10


def test_movimiento_desincronizado_rechazado(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        _mov(c, "ajuste_positivo", 1, 1, 3)  # stock real: 10
    assert "MOVIMIENTO_DESINCRONIZADO" in _err(exc)


def test_no_se_puede_quedar_en_negativo(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        _mov(c, "salida_venta", -1, 11, 10)
    assert _codigo(exc) == CHECK_VIOLADO
    assert "ck_movimientos_stock_posterior_no_negativo" in _err(exc)
    assert _stock(engine) == 10


def test_signo_incoherente_con_tipo_rechazado(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        _mov(c, "perdida", 1, 1, 10)
    assert _codigo(exc) == CHECK_VIOLADO
    assert "ck_movimientos_stock_signo_segun_tipo" in _err(exc)


def test_stock_inicial_duplicado_rechazado(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        _mov(c, "stock_inicial", 1, 5, 10)
    assert "STOCK_INICIAL_DUPLICADO" in _err(exc)


def test_clave_idempotencia_duplicada_rechazada(engine, base):
    clave = str(uuid.uuid4())
    with engine.begin() as c:
        _mov(c, "perdida", -1, 1, 10, clave=clave)
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        _mov(c, "perdida", -1, 1, 9, clave=clave)
    assert _codigo(exc) == CLAVE_DUPLICADA
    assert "uq_movimientos_stock_clave_idempotencia" in _err(exc)
    assert _stock(engine) == 9


@pytest.mark.parametrize(
    "sentencia",
    [
        "UPDATE movimientos_stock SET cantidad = 1 WHERE id = 1",
        "DELETE FROM movimientos_stock WHERE id = 1",
    ],
)
def test_movimientos_inmutables(engine, base, sentencia):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(text(sentencia))
    assert "INMUTABLE" in _err(exc)


def test_auditoria_inmutable(engine, base):
    with engine.begin() as c:
        c.execute(text("INSERT INTO auditoria (accion, entidad) VALUES ('prueba', 'test')"))
    for sentencia in ("UPDATE auditoria SET accion='x'", "DELETE FROM auditoria"):
        with pytest.raises(DBAPIError) as exc, engine.begin() as c:
            c.execute(text(sentencia))
        assert _codigo(exc) == SIGNAL_TRIGGER and "INMUTABLE" in _err(exc)


def test_venta_solo_admite_anulacion(engine, base):
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ventas (numero, usuario_id, fecha, subtotal, descuento, total, "
                "metodo_pago, clave_idempotencia, hash_payload) VALUES "
                "(1, 1, UTC_TIMESTAMP(6), 300, 0, 300, 'efectivo', :k, REPEAT('a', 64))"
            ),
            {"k": str(uuid.uuid4())},
        )
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(text("UPDATE ventas SET total = 1, subtotal = 1 WHERE id = 1"))
    assert "VENTA_INMUTABLE" in _err(exc)
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(text("DELETE FROM ventas WHERE id = 1"))
    assert "SIN_BORRADO" in _err(exc)
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE ventas SET estado='anulada', anulada_por=1, anulada_en=UTC_TIMESTAMP(6), "
                "motivo_anulacion='prueba' WHERE id = 1"
            )
        )
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(text("UPDATE ventas SET motivo_anulacion='otro' WHERE id = 1"))
    assert "VENTA_ANULADA" in _err(exc)


def test_total_de_venta_debe_cuadrar(engine, base):
    with pytest.raises(DBAPIError) as exc, engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ventas (numero, usuario_id, fecha, subtotal, descuento, total, "
                "metodo_pago, clave_idempotencia, hash_payload) VALUES "
                "(2, 1, UTC_TIMESTAMP(6), 300, 10, 300, 'efectivo', :k, REPEAT('a', 64))"
            ),
            {"k": str(uuid.uuid4())},
        )
    assert _codigo(exc) == CHECK_VIOLADO
    assert "ck_ventas_total_exacto" in _err(exc)


def test_cuit_validado_por_regexp(engine, base):
    """El CHECK con REGEXP funciona en MySQL 8.4: rechaza formatos inválidos, acepta 11 dígitos."""
    # Valores de hasta 11 caracteres (uno más largo lo rechaza antes el modo estricto: 1406).
    for cuit in ("20-1", "20-12345678", "2012345678X", "20 12345678"):
        with pytest.raises(DBAPIError) as exc, engine.begin() as c:
            c.execute(
                text("INSERT INTO proveedores (nombre_comercial, cuit) VALUES ('P', :c)"),
                {"c": cuit},
            )
        assert _codigo(exc) == CHECK_VIOLADO
        assert "ck_proveedores_cuit_formato" in _err(exc)
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO proveedores (nombre_comercial, cuit) VALUES ('P', '20123456789')")
        )
        c.execute(text("INSERT INTO proveedores (nombre_comercial) VALUES ('Sin CUIT')"))


def test_salidas_concurrentes_no_pisan_el_stock(engine, base):
    """Dos transacciones leen el mismo stock y registran una salida a la vez.

    Sin bloqueos en la aplicación, la base igual debe impedir la "actualización perdida":
    una confirma y la otra es rechazada por los triggers.
    """
    import threading

    stock_inicial = _stock(engine)
    errores: list[str] = []

    c1 = engine.connect()
    t1 = c1.begin()
    _mov(c1, "salida_venta", -1, 2, stock_inicial)  # T1 retiene el bloqueo de la variante

    def segunda():
        try:
            with engine.begin() as c2:
                _mov(c2, "salida_venta", -1, 3, stock_inicial)  # se bloquea hasta que T1 confirme
        except DBAPIError as exc:
            errores.append(str(exc.orig))

    hilo = threading.Thread(target=segunda)
    hilo.start()
    esperar_bloqueo(c1)
    t1.commit()
    c1.close()
    hilo.join(timeout=30)

    assert not hilo.is_alive()
    assert len(errores) == 1, "la segunda salida concurrente debía ser rechazada"
    assert "STOCK_SIN_MOVIMIENTO" in errores[0] or "MOVIMIENTO_DESINCRONIZADO" in errores[0]
    assert _stock(engine) == stock_inicial - 2


def test_conciliacion_sin_diferencias(engine, base):
    with engine.connect() as c:
        resultado = conciliacion.verificar(c)
    assert resultado == {"saldos_descuadrados": [], "cadena_rota": []}

"""Núcleo de la Etapa 3 sin base de datos: transacciones, idempotencia, respuestas, auditoría,
contraseñas y validaciones."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError, OperationalError

from app.errors import ConflictoError, ValidacionError
from app.extensions import db
from app.models import Categoria
from app.security import passwords
from app.services import auditoria, idempotencia
from app.services.transacciones import ejecutar_transaccion, traducir_error_db
from app.services.verificacion import (
    permisos_esperados,
    privilegios_excesivos,
    privilegios_faltantes,
)
from app.validacion import normalizar_cuit, normalizar_email


class _Orig(Exception):
    pass


def _error_mysql(codigo: int, mensaje: str = "", clase=DBAPIError):
    return clase("SQL", None, _Orig(codigo, mensaje))


# ------------------------------------------------------------------ transacciones
def test_reintenta_ante_deadlock_y_luego_confirma(app):
    llamadas, esperas = [], []

    def operacion(session):
        llamadas.append(1)
        if len(llamadas) == 1:
            raise _error_mysql(1213, "Deadlock found", OperationalError)
        return "ok"

    with app.app_context():
        assert ejecutar_transaccion(operacion, dormir=esperas.append) == "ok"
    assert len(llamadas) == 2 and len(esperas) == 1


def test_reintenta_ante_lock_wait_timeout_hasta_el_limite(app):
    llamadas = []

    def operacion(session):
        llamadas.append(1)
        raise _error_mysql(1205, "Lock wait timeout exceeded", OperationalError)

    with app.app_context(), pytest.raises(OperationalError):
        ejecutar_transaccion(operacion, intentos=3, dormir=lambda s: None)
    assert len(llamadas) == 3


def test_no_reintenta_errores_no_transitorios(app):
    llamadas = []

    def operacion(session):
        llamadas.append(1)
        raise _error_mysql(3819, "Check constraint 'ck_x' is violated.")

    with app.app_context(), pytest.raises(ValidacionError):
        ejecutar_transaccion(operacion, dormir=lambda s: None)
    assert len(llamadas) == 1


def test_rechaza_cambios_pendientes_fuera_de_control(app):
    with app.app_context():
        db.session.add(Categoria(nombre="pendiente"))
        with pytest.raises(RuntimeError):
            ejecutar_transaccion(lambda s: None)
        db.session.expunge_all()


@pytest.mark.parametrize(
    ("codigo", "mensaje", "tipo", "code", "detalle"),
    [
        (
            1644,
            "STOCK_SIN_MOVIMIENTO: el stock solo cambia mediante un movimiento registrado",
            ConflictoError,
            "stock_sin_movimiento",
            None,
        ),
        (
            3819,
            "Check constraint 'ck_proveedores_cuit_formato' is violated.",
            ValidacionError,
            "restriccion_violada",
            "ck_proveedores_cuit_formato",
        ),
        (
            1062,
            "Duplicate entry 'Ropa' for key 'categorias.uq_categorias_nombre'",
            ConflictoError,
            "duplicado",
            "categorias.uq_categorias_nombre",
        ),
        (1452, "Cannot add or update a child row", ValidacionError, "referencia_inexistente", None),
        (1406, "Data too long for column 'cuit'", ValidacionError, "valor_demasiado_largo", None),
    ],
)
def test_traduccion_de_errores_mysql(codigo, mensaje, tipo, code, detalle):
    error = traducir_error_db(_error_mysql(codigo, mensaje))
    assert isinstance(error, tipo) and error.code == code
    if detalle:
        assert error.details["restriccion"] == detalle
    # El valor duplicado nunca se expone al cliente.
    assert "Ropa" not in error.message


def test_error_desconocido_no_se_traduce():
    assert traducir_error_db(_error_mysql(1142, "denied")) is None


# ------------------------------------------------------------------ idempotencia
def test_hash_independiente_del_orden_de_claves():
    a = idempotencia.hash_payload({"b": 1, "a": [1, 2], "c": {"y": 1, "x": 2}})
    b = idempotencia.hash_payload({"c": {"x": 2, "y": 1}, "a": [1, 2], "b": 1})
    assert a == b and len(a) == 64


def test_hash_distingue_cambios_de_datos():
    assert idempotencia.hash_payload({"cantidad": 1}) != idempotencia.hash_payload({"cantidad": 2})


def test_hash_normaliza_decimales():
    assert idempotencia.hash_payload({"p": Decimal("10.0")}) == idempotencia.hash_payload(
        {"p": Decimal("10.00")}
    )


@pytest.mark.parametrize("clave", [None, "", "corta", "con espacios 123", "x" * 81, "-empieza-mal"])
def test_clave_idempotencia_invalida(clave):
    with pytest.raises(ValidacionError) as exc:
        idempotencia.validar_clave(clave)
    assert exc.value.code == "clave_idempotencia_invalida"


def test_clave_idempotencia_valida():
    uuid = "3f2b8c1e-9a4d-4c55-8f1e-2b7d9c0a1e34"
    assert idempotencia.validar_clave(uuid) == uuid


# ------------------------------------------------------------------ respuestas / JSON
def test_json_fechas_utc_y_decimales_exactos(app):
    with app.app_context():
        texto = app.json.dumps(
            {"f": datetime(2026, 11, 23, 15, 30, 0), "m": Decimal("1500.50"), "t": "ñandú"}
        )
    assert '"2026-11-23T15:30:00Z"' in texto
    assert '"1500.50"' in texto
    assert "ñandú" in texto


@pytest.mark.parametrize(
    "query", ["pagina=0", "pagina=abc", "por_pagina=0", "por_pagina=101", "por_pagina=-5"]
)
def test_paginacion_invalida(app, query):
    from app.api.respuestas import parametros_paginacion

    with app.test_request_context(f"/?{query}"), pytest.raises(ValidacionError):
        parametros_paginacion()


def test_paginacion_por_defecto_y_valida(app):
    from app.api.respuestas import parametros_paginacion

    with app.test_request_context("/"):
        p = parametros_paginacion()
        assert (p.pagina, p.por_pagina, p.offset) == (1, 25, 0)
    with app.test_request_context("/?pagina=3&por_pagina=10"):
        assert parametros_paginacion().offset == 20


def test_orden_solo_campos_permitidos(app):
    from app.api.respuestas import parametro_orden
    from app.models import Auditoria

    permitidos = {"id": Auditoria.id, "fecha": Auditoria.fecha}
    with app.test_request_context("/?orden=-fecha,id"):
        clausulas = parametro_orden(permitidos, "-id")
        assert len(clausulas) == 2
    with app.test_request_context("/?orden=password_hash"), pytest.raises(ValidacionError):
        parametro_orden(permitidos, "-id")


# ------------------------------------------------------------------ auditoría
def test_auditoria_enmascara_datos_sensibles():
    datos = {
        "email": "a@example.com",
        "password": "secreta",
        "password_hash": "$argon2id$...",
        "anidado": {"token": "abc", "precio": Decimal("1.50")},
        "lista": [{"api_key": "k"}],
    }
    saneado = auditoria.sanear(datos)
    assert saneado["password"] == saneado["password_hash"] == "***"
    assert saneado["anidado"] == {"token": "***", "precio": "1.50"}
    assert saneado["lista"] == [{"api_key": "***"}]
    assert saneado["email"] == "a@example.com"


def test_auditoria_exige_formato_de_accion(app):
    with app.test_request_context("/"), pytest.raises(ValueError):
        auditoria.registrar(db.session, "accion invalida", "x")


# ------------------------------------------------------------------ contraseñas y validaciones
def test_password_argon2id_y_verificacion():
    h = passwords.hashear("una frase larga y segura 42")
    assert h.startswith("$argon2id$")
    assert passwords.verificar(h, "una frase larga y segura 42")
    assert not passwords.verificar(h, "otra cosa")
    assert not passwords.verificar("hash-roto", "x")


@pytest.mark.parametrize(
    ("password", "esperado"),
    [
        ("corta", "al menos"),
        ("aaaaaaaaaaaaaaaa", "predecible"),
        ("password1234", "predecible"),
        ("camila.gomez-2026!", "nombre ni tu email"),
    ],
)
def test_politica_de_password(password, esperado):
    problemas = passwords.problemas_politica(password, email="camila.gomez@example.com")
    assert any(esperado in p for p in problemas)


def test_politica_acepta_frase_larga():
    assert passwords.problemas_politica("tres palabras al azar 2026", email="a@example.com") == []


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("20-12345678-6", "20123456786"),
        ("20123456786", "20123456786"),
        ("20123456789", None),  # dígito verificador incorrecto
        ("2012345678", None),
        ("abc", None),
        ("", None),
    ],
)
def test_cuit(entrada, esperado):
    assert normalizar_cuit(entrada) == esperado


def test_email():
    assert normalizar_email("  Ana@Example.COM ") == "ana@example.com"
    assert normalizar_email("sin-arroba") is None


# ------------------------------------------------------------------ verificación de privilegios
def test_privilegios_minimos_no_se_marcan():
    grants = [
        "GRANT USAGE ON *.* TO `stock_app`@`127.0.0.1`",
        "GRANT SELECT, INSERT ON `aemicode_stock`.`movimientos_stock` TO `stock_app`@`127.0.0.1`",
        "GRANT SELECT, INSERT, UPDATE ON `aemicode_stock`.`ventas` TO `stock_app`@`127.0.0.1`",
        "GRANT SELECT, INSERT, DELETE ON `aemicode_stock`.`idempotencia` TO `stock_app`@`127.0.0.1`",
    ]
    assert privilegios_excesivos(grants) == []


def test_privilegios_excesivos_se_detectan():
    grants = [
        "GRANT ALL PRIVILEGES ON `aemicode_stock`.* TO `x`@`%`",
        "GRANT SELECT, INSERT, DELETE ON `aemicode_stock`.`movimientos_stock` TO `x`@`%`",
        "GRANT SELECT, DROP ON `aemicode_stock`.`usuarios` TO `x`@`%`",
    ]
    problemas = privilegios_excesivos(grants)
    assert len(problemas) == 3


def _grants_de_plantilla(base="aemicode_stock", sin=()):
    return ["GRANT USAGE ON *.* TO `stock_app`@`127.0.0.1`"] + [
        f"GRANT {', '.join(sorted(p))} ON `{base}`.`{t}` TO `stock_app`@`127.0.0.1`"
        for t, p in permisos_esperados().items()
        if t not in sin
    ]


def test_permisos_esperados_salen_de_la_plantilla():
    esperados = permisos_esperados()
    assert esperados["clientes"] == {"SELECT", "INSERT", "UPDATE"}
    assert esperados["imputaciones"] == {"SELECT", "INSERT"}
    assert esperados["precios_lista"] == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    assert "alembic_version" in esperados


def test_permisos_completos_no_se_marcan():
    esperados = permisos_esperados()
    assert privilegios_faltantes(_grants_de_plantilla(), "aemicode_stock", esperados) == []
    # Un GRANT sobre toda la base (o con comodines que la incluyen) cubre todas las tablas.
    amplio = ["GRANT ALL PRIVILEGES ON `aemicode\\_stock\\_test\\_%`.* TO `x`@`%`"]
    assert privilegios_faltantes(amplio, "aemicode_stock_test_ab12", esperados) == []


def test_permisos_faltantes_tras_migracion_sin_grants_app():
    """Base con los permisos de 0001 pero sin volver a ejecutar grants_app tras la 0003."""
    nuevas = ("clientes", "pedidos", "cobros", "imputaciones")
    problemas = privilegios_faltantes(
        _grants_de_plantilla(sin=nuevas), "aemicode_stock", permisos_esperados()
    )
    assert [p.split(":")[0] for p in problemas] == sorted(nuevas)
    # Permisos otorgados en OTRA base no cuentan.
    otra = privilegios_faltantes(
        _grants_de_plantilla(base="otra"), "aemicode_stock", permisos_esperados()
    )
    assert len(otra) == len(permisos_esperados())

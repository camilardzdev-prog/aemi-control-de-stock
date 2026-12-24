"""Contra MySQL 8 real: búsqueda rápida de variantes (una sola consulta) y listado
de productos apoyado en FULLTEXT, prefijo de SKU y código de barras exacto."""

from __future__ import annotations

from urllib.parse import urlencode

import pytest
from sqlalchemy import event

from app.extensions import db
from app.services import busqueda
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
CLAVES_DE_COSTO = {"precio_compra", "margen", "margen_porcentaje"}


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(
        url_base_temporal, password_admin=PWD_ADMIN, password_empleado=PWD_EMPLEADO
    )


@pytest.fixture
def app_busqueda(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_busqueda):
    nav = Navegador(app_busqueda)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_busqueda):
    nav = Navegador(app_busqueda)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _variante(sku, stock, codigo=None, **extra):
    datos = {"sku": sku, "precio_compra": "100.00", "precio_venta": "250.00"}
    datos |= {"stock_inicial": stock, **extra}
    if codigo:
        datos["codigo_barras"] = codigo
    return datos


def _crear(admin, nombre, variantes, descripcion=None):
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": nombre,
            "descripcion": descripcion,
            "tiene_variantes": len(variantes) > 1,
            "variantes": variantes,
        },
    )
    assert r.status_code == 201, r.get_json()
    return r.get_json()["data"]


def test_catalogo_de_prueba(admin):
    """Carga el catálogo que usan los demás tests del módulo (corren en orden)."""
    _crear(
        admin,
        "Remera de algodón azul",
        [
            _variante("BUS-REM-M", 5, "7791234500017", atributos={"talle": "M"}),
            _variante("BUS-REM-L", 0, atributos={"talle": "L"}),
        ],
    )
    _crear(admin, "Remera lisa negra", [_variante("BUS-LISA", 2)])
    _crear(admin, "Pantalón jean", [_variante("BUS-PAN", 4)], descripcion="Algodón elastizado")
    _crear(admin, "Buzo 50% lana", [_variante("BUS-BUZO", 1)])
    baja = _crear(admin, "Remera discontinuada", [_variante("BUS-BAJA", 3)])
    r = admin.patch(f"/api/v1/productos/{baja['id']}", {"activo": False})
    assert r.status_code == 200, r.get_json()


def _buscar(nav, **params):
    r = nav.get(f"/api/v1/variantes?{urlencode(params)}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["data"]


def _skus(nav, **params):
    return [v["sku"] for v in _buscar(nav, **params)]


def test_palabras_en_cualquier_orden_sin_acentos_y_por_prefijo(admin):
    assert set(_skus(admin, q="azul remera")) == {"BUS-REM-M", "BUS-REM-L"}
    assert set(_skus(admin, q="rem")) == {"BUS-REM-M", "BUS-REM-L", "BUS-LISA"}
    # "algodon" sin tilde: nombre de la remera y descripción del pantalón
    assert set(_skus(admin, q="algodon")) == {"BUS-REM-M", "BUS-REM-L", "BUS-PAN"}


def test_palabras_cortas_y_vacias_no_impiden_encontrar(admin):
    # "de" no está en el índice FULLTEXT: exigirla no encontraría nada
    assert set(_skus(admin, q="remera de algodón")) == {"BUS-REM-M", "BUS-REM-L"}
    # sin palabras indexables: prefijo del nombre con su índice
    assert _skus(admin, q="Pa") == ["BUS-PAN"]


def test_sku_por_prefijo_y_codigo_exacto_primero(admin):
    assert _skus(admin, q="BUS-REM") == ["BUS-REM-L", "BUS-REM-M"]
    assert _skus(admin, q="7791234500017") == ["BUS-REM-M"]
    assert _skus(admin, q="779123450001") == []  # el código de barras no busca por prefijo


def test_respuesta_trae_producto_y_respeta_stock_y_activos(admin):
    variantes = _buscar(admin, q="remera", con_stock=1)
    assert {v["sku"] for v in variantes} == {"BUS-REM-M", "BUS-LISA"}  # sin stock 0 ni bajas
    rem = next(v for v in variantes if v["sku"] == "BUS-REM-M")
    assert rem["producto"]["nombre"] == "Remera de algodón azul"
    assert rem["stock_actual"] == 5 and rem["precio_venta"] == "250.00"
    assert rem["atributos"] == {"talle": "M"}
    assert "BUS-BAJA" not in _skus(admin, q="discontinuada")


def test_operadores_y_comodines_no_llegan_a_la_consulta(admin):
    for texto in ['+buzo* -lana ("', "50%", "@3 ~lana", "_", "<>"]:
        r = admin.get(f"/api/v1/variantes?{urlencode({'q': texto})}")
        assert r.status_code == 200, (texto, r.get_json())
    assert _skus(admin, q="50%") == []  # "%" literal: no es comodín
    assert _skus(admin, q='+buzo* -lana ("') == ["BUS-BUZO"]  # solo cuentan las palabras


def test_limite_y_validacion(admin):
    assert len(_buscar(admin, q="BUS", limite=2)) == 2
    for params, campo in [
        ({}, "q"),
        ({"q": " "}, "q"),
        ({"q": "x" * 101}, "q"),
        ({"q": "rem", "limite": 0}, "limite"),
        ({"q": "rem", "limite": 51}, "limite"),
        ({"q": "rem", "con_stock": 2}, "con_stock"),
    ]:
        r = admin.get(f"/api/v1/variantes?{urlencode(params)}")
        assert r.status_code == 422, params
        assert campo in r.get_json()["error"]["details"]["campos"]


def test_costos_solo_para_quien_puede_verlos(admin, empleado):
    assert set(_buscar(admin, q="BUS-LISA")[0]) >= CLAVES_DE_COSTO
    assert not CLAVES_DE_COSTO & set(_buscar(empleado, q="BUS-LISA")[0])


def test_busqueda_hace_una_sola_consulta(app_busqueda):
    with app_busqueda.app_context():
        sentencias = []

        def contar(conn, cursor, statement, *args):
            sentencias.append(statement)

        event.listen(db.engine, "before_cursor_execute", contar)
        try:
            resultado = busqueda.buscar_variantes(db.session, "remera algodón", limite=20)
        finally:
            event.remove(db.engine, "before_cursor_execute", contar)
            db.session.rollback()
    assert len(resultado) == 2
    assert len(sentencias) == 1
    assert "MATCH" in sentencias[0] and "%%" not in sentencias[0].split("LIKE")[0]


def test_plan_usa_indice_fulltext(app_busqueda):
    with app_busqueda.app_context():
        capturadas = []

        def capturar(conn, cursor, statement, parameters, *args):
            capturadas.append((statement, parameters))

        event.listen(db.engine, "before_cursor_execute", capturar)
        try:
            busqueda.buscar_variantes(db.session, "remera", limite=5)
        finally:
            event.remove(db.engine, "before_cursor_execute", capturar)
        sql, params = capturadas[0]
        cursor = db.session.connection().connection.cursor()
        cursor.execute("EXPLAIN " + sql, params)
        columnas = [d[0] for d in cursor.description]
        claves = {fila[columnas.index("key")] for fila in cursor.fetchall()}
        db.session.rollback()
    assert "ft_productos_nombre_descripcion" in claves


def test_listado_de_productos_usa_la_misma_busqueda(admin):
    def nombres(**params):
        r = admin.get(f"/api/v1/productos?{urlencode(params)}")
        assert r.status_code == 200, r.get_json()
        return [p["nombre"] for p in r.get_json()["data"]], r.get_json()["meta"]["total"]

    assert nombres(q="azul remera") == (["Remera de algodón azul"], 1)
    assert nombres(q="BUS-PAN") == (["Pantalón jean"], 1)
    assert nombres(q="7791234500017") == (["Remera de algodón azul"], 1)
    # agregados solo de los productos encontrados, combinables con los filtros de estado
    lista, total = nombres(q="remera", activo="todos", orden="nombre")
    assert total == 3 and lista[0] == "Remera de algodón azul"
    assert nombres(q="remera", estado="agotado") == (["Remera de algodón azul"], 1)
    fila = admin.get("/api/v1/productos?q=BUS-REM").get_json()["data"][0]
    assert (fila["stock_total"], fila["cantidad_variantes"], fila["variantes_agotadas"]) == (
        5,
        2,
        1,
    )


def test_variantes_por_id_para_retomar_una_carga(admin, empleado):
    def pedir(nav, ids):
        return nav.get(f"/api/v1/variantes?ids={ids}")

    elegida = admin.get("/api/v1/variantes?q=remera").get_json()["data"][0]
    r = pedir(empleado, f"{elegida['id']},999999")
    assert r.status_code == 200
    (dato,) = r.get_json()["data"]  # la que no existe se omite
    assert (dato["id"], dato["producto"]) == (elegida["id"], elegida["producto"])
    assert "precio_compra" not in dato  # sin permiso para ver costos
    for invalido in ("", "1,", "a", "0", "-1", ",".join(["1"] * 51)):
        assert pedir(admin, invalido).status_code == 422, invalido

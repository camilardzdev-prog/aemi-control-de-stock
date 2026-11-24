"""Precisión de punta a punta contra MySQL real: redondeo comercial en informes y márgenes,
importes máximos sin errores de base y ventas/compras con muchas líneas exactas."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
V: dict[str, int] = {}


@pytest.fixture(scope="module")
def engine_directo(url_base_temporal):
    eng = create_engine(
        url_base_temporal,
        isolation_level="READ COMMITTED",
        connect_args=engine_options()["connect_args"],
    )
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(
        url_base_temporal, password_admin=PWD_ADMIN, password_empleado=PWD_EMPLEADO
    )


@pytest.fixture
def admin(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    nav = Navegador(app)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    yield nav
    with app.app_context():
        db.engine.dispose()


def _producto(admin, sku, compra, venta, stock):
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": f"Producto {sku}",
            "variantes": [
                {"sku": sku, "precio_compra": compra, "precio_venta": venta, "stock_inicial": stock}
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    V[sku] = r.get_json()["data"]["variantes"][0]["id"]
    return r.get_json()["data"]


def _vender(admin, items, **extra):
    return admin.post("/api/v1/ventas", {"items": items, "metodo_pago": "efectivo", **extra})


def test_margen_porcentual_redondeo_comercial(admin):
    # margen 0.98 / 8.00 = 12.25 % -> 12.3 (el redondeo bancario daría 12.2)
    variante = _producto(admin, "PRE-MARGEN", "7.02", "8.00", 50)["variantes"][0]
    assert variante["margen"] == "0.98" and variante["margen_porcentaje"] == "12.3"


def test_ticket_promedio_redondeo_comercial(admin):
    _producto(admin, "PRE-A", "1.00", "10.00", 10)
    _producto(admin, "PRE-B", "1.00", "10.01", 10)
    assert _vender(admin, [{"variante_id": V["PRE-A"], "cantidad": 1}]).status_code == 201
    assert _vender(admin, [{"variante_id": V["PRE-B"], "cantidad": 1}]).status_code == 201
    totales = admin.get("/api/v1/informes/ventas").get_json()["data"]["totales"]
    # (10.00 + 10.01) / 2 = 10.005 -> 10.01 (bancario: 10.00)
    assert totales["importe_total"] == "20.01" and totales["ticket_promedio"] == "10.01"


def test_muchas_lineas_suman_exacto(admin, engine_directo):
    items = []
    for i in range(30):
        _producto(admin, f"PRE-C{i:02d}", "0.05", "0.10", 5)
        items.append({"variante_id": V[f"PRE-C{i:02d}"], "cantidad": 3})
    r = _vender(admin, items, descuento="0.01", total_esperado="8.99")
    assert r.status_code == 201, r.get_json()
    venta = r.get_json()["data"]
    # 30 líneas x (0.10 x 3) = 9.00 exacto; - 0.01 = 8.99 ; costo 30 x 0.15 = 4.50
    assert (venta["subtotal"], venta["total"], venta["costo_total"], venta["margen"]) == (
        "9.00",
        "8.99",
        "4.50",
        "4.49",
    )
    with engine_directo.connect() as c:
        suma_lineas = c.execute(
            text("SELECT SUM(subtotal) FROM detalle_ventas WHERE venta_id=:v"), {"v": venta["id"]}
        ).scalar()
    assert suma_lineas == Decimal("9.00")


def test_importe_maximo_exacto_y_excedido_sin_error_500(admin, engine_directo):
    maximo = "999999999999.99"
    _producto(admin, "PRE-MAX", "1.00", maximo, 5)
    r = _vender(admin, [{"variante_id": V["PRE-MAX"], "cantidad": 1}], total_esperado=maximo)
    assert (
        r.status_code == 201 and r.get_json()["data"]["total"] == maximo
    )  # el máximo entra exacto
    ventas_antes = engine_directo.connect().execute(text("SELECT COUNT(*) FROM ventas")).scalar()
    r = _vender(admin, [{"variante_id": V["PRE-MAX"], "cantidad": 2}])
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "importe_excedido"
    assert (
        engine_directo.connect().execute(text("SELECT COUNT(*) FROM ventas")).scalar()
        == ventas_antes
    )
    # Precio por encima del máximo: lo rechaza la validación, no la base
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": "Fuera de rango",
            "variantes": [
                {"sku": "PRE-FUERA", "precio_compra": 1, "precio_venta": "1000000000000.00"}
            ],
        },
    )
    assert r.status_code == 422


def test_notacion_cientifica_rechazada_en_la_api(admin, engine_directo):
    productos_antes = (
        engine_directo.connect().execute(text("SELECT COUNT(*) FROM productos")).scalar()
    )
    for precio in ("1e3", "1E3", "+100", "1_000"):
        r = admin.post(
            "/api/v1/productos",
            {
                "nombre": "Científico",
                "variantes": [
                    {"sku": "PRE-CIENT", "precio_compra": "1.00", "precio_venta": precio}
                ],
            },
        )
        assert r.status_code == 422, precio
        assert "precio_venta" in str(r.get_json()["error"]["details"]), precio
    r = _vender(admin, [{"variante_id": V["PRE-A"], "cantidad": 1}], descuento="1e0")
    assert r.status_code == 422 and "descuento" in r.get_json()["error"]["details"]["campos"]
    assert (
        engine_directo.connect().execute(text("SELECT COUNT(*) FROM productos")).scalar()
        == productos_antes
    )


def test_compra_con_costos_exactos_y_tope(admin, engine_directo):
    proveedor = admin.post(
        "/api/v1/proveedores", {"nombre_comercial": "Proveedor Precisión"}
    ).get_json()["data"]["id"]
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": proveedor,
            "items": [
                {"variante_id": V["PRE-A"], "cantidad": 3, "costo_unitario": "0.10"},
                {"variante_id": V["PRE-B"], "cantidad": 7, "costo_unitario": "1.15"},
            ],
        },
    )
    assert r.status_code == 201 and r.get_json()["data"]["total"] == "8.35"  # 0.30 + 8.05
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": proveedor,
            "items": [
                {"variante_id": V["PRE-A"], "cantidad": 2, "costo_unitario": "999999999999.99"}
            ],
        },
    )
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "importe_excedido"
    with engine_directo.connect() as c:
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}

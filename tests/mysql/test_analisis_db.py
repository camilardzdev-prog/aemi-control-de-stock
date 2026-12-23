"""Panel de análisis contra MySQL 8 real: serie y comparación con el período anterior en la
zona horaria del negocio, sin anuladas, márgenes solo con permiso, participación por
categoría y medio de pago, baja rotación e inventario por categoría."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
PWD_AUDITOR = "control independiente anual 2026"
X: dict[str, int] = {}
CLAVES_COSTO = {"costo", "margen", "valor_costo", "margen_pct", "margen_porcentaje", "costo_total"}


@pytest.fixture(scope="module")
def engine_directo(url_base_temporal):
    eng = create_engine(url_base_temporal, connect_args=engine_options()["connect_args"])
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(
        url_base_temporal, password_admin=PWD_ADMIN, password_empleado=PWD_EMPLEADO
    )


@pytest.fixture
def app_an(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


def _entrar(app, email, pwd):
    nav = Navegador(app)
    assert nav.login(email, pwd).status_code == 200
    return nav


@pytest.fixture
def admin(app_an):
    return _entrar(app_an, "admin@example.com", PWD_ADMIN)


def _claves(valor) -> set[str]:
    if isinstance(valor, dict):
        return set(valor) | set().union(*(_claves(v) for v in valor.values()))
    if isinstance(valor, list):
        return set().union(*(_claves(v) for v in valor)) if valor else set()
    return set()


def _venta_historica(
    engine,
    numero,
    dias_atras,
    variante,
    cantidad,
    precio,
    costo,
    *,
    estado="confirmada",
    metodo="efectivo",
    usuario=1,
):
    """Venta con fecha pasada insertada directo (sin movimientos: no afecta stock ni conciliación)."""
    fecha = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=dias_atras)
    total = cantidad * precio
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ventas (numero, usuario_id, fecha, subtotal, descuento, total, metodo_pago, estado,"
                " anulada_por, anulada_en, motivo_anulacion, clave_idempotencia, hash_payload)"
                " VALUES (:n, :u, :f, :t, 0, :t, :m, :e, :ap, :ae, :mo, UUID(), REPEAT('a', 64))"
            ),
            {"n": numero, "u": usuario, "f": fecha, "t": total, "m": metodo, "e": estado,
             "ap": usuario if estado == "anulada" else None, "ae": fecha if estado == "anulada" else None,
             "mo": "prueba" if estado == "anulada" else None},
        )  # fmt: skip
        vid = c.execute(text("SELECT id FROM ventas WHERE numero = :n"), {"n": numero}).scalar()
        c.execute(
            text(
                "INSERT INTO detalle_ventas (venta_id, variante_id, cantidad, precio_unitario, costo_unitario, subtotal)"
                " VALUES (:v, :var, :c, :p, :co, :s)"
            ),
            {"v": vid, "var": variante, "c": cantidad, "p": precio, "co": costo, "s": total},
        )


def test_preparacion(admin, engine_directo, cuentas):
    cat = admin.post("/api/v1/categorias", {"nombre": "Bebidas"}).get_json()["data"]["id"]
    for sku, cat_id, stock in (("AN-A", cat, 50), ("AN-B", None, 30), ("AN-QUIETO", cat, 7)):
        r = admin.post("/api/v1/productos", {"nombre": f"Producto {sku}", "categoria_id": cat_id,
                       "variantes": [{"sku": sku, "precio_compra": "60.00", "precio_venta": "100.00", "stock_inicial": stock}]})  # fmt: skip
        assert r.status_code == 201, r.get_json()
        X[sku] = r.get_json()["data"]["variantes"][0]["id"]
    admin.post(
        "/api/v1/usuarios",
        {
            "nombre": "Auditora",
            "email": "auditora@example.com",
            "rol": "auditor",
            "password": PWD_AUDITOR,
        },
    )
    # Período actual (últimos 7 días): hoy por la API + 3 días atrás; anterior: 10 días atrás.
    assert (
        admin.post(
            "/api/v1/ventas",
            {"items": [{"variante_id": X["AN-A"], "cantidad": 2}], "metodo_pago": "efectivo"},
        ).status_code
        == 201
    )
    _venta_historica(engine_directo, 900, 3, X["AN-B"], 1, 100, 60, metodo="transferencia")
    _venta_historica(engine_directo, 901, 3, X["AN-A"], 5, 100, 60, estado="anulada")  # no cuenta
    _venta_historica(engine_directo, 902, 10, X["AN-A"], 1, 100, 60)


def test_inicio_compara_con_el_periodo_anterior(app_an, admin):
    """El gráfico de Inicio usa las mismas cifras que Análisis, sin costos ni anuladas."""
    d = admin.get("/api/v1/dashboard?dias=7").get_json()["data"]["ventas"]
    panel = admin.get(
        f"/api/v1/analisis/ventas?agrupar=dia&desde={_dias(6)}&hasta={_dias(0)}"
    ).get_json()["data"]
    for serie, puntos in (("serie", "actual"), ("serie_anterior", "anterior")):
        assert [(p["fecha"], p["importe_total"], p["cantidad_ventas"]) for p in d[serie]] == [
            (p["grupo"], p["importe"], p["ventas"]) for p in panel[puntos]["puntos"]
        ]
        assert not _claves(d[serie]) & CLAVES_COSTO
    assert (d["serie_anterior"][0]["fecha"], d["serie_anterior"][-1]["fecha"]) == (
        _dias(13),
        _dias(7),
    )
    assert [p["importe_total"] for p in d["serie_anterior"] if p["cantidad_ventas"]] == ["100.00"]

    # Sin permiso de costos, la misma comparación; sin permiso de ventas, nada de ventas.
    auditora = _entrar(app_an, "auditora@example.com", PWD_AUDITOR)
    sin_costos = auditora.get("/api/v1/dashboard?dias=7").get_json()["data"]
    assert sin_costos["ventas"]["serie_anterior"] == d["serie_anterior"]
    assert not _claves(sin_costos["ventas"]) & CLAVES_COSTO
    deposito = {"nombre": "Depósito", "email": "deposito@example.com", "rol": "deposito"}
    assert admin.post("/api/v1/usuarios", {**deposito, "password": PWD_AUDITOR}).status_code == 201
    sin_ventas = _entrar(app_an, deposito["email"], PWD_AUDITOR).get("/api/v1/dashboard?dias=7")
    assert sin_ventas.status_code == 200 and "ventas" not in sin_ventas.get_json()["data"]


def test_serie_y_comparacion(admin):
    r = admin.get("/api/v1/analisis/ventas?agrupar=dia&desde=" + _dias(6) + "&hasta=" + _dias(0))
    assert r.status_code == 200, r.get_json()
    datos = r.get_json()["data"]
    actual, anterior = datos["actual"], datos["anterior"]
    assert len(actual["puntos"]) == 7 and len(anterior["puntos"]) == 7
    assert (
        actual["totales"]["importe_total"] == "300.00"
    )  # 200 hoy + 100 hace 3 días (sin la anulada)
    assert actual["totales"]["cantidad_ventas"] == 2
    assert anterior["totales"]["importe_total"] == "100.00"
    assert datos["variaciones"]["importe_pct"] == "200.0"
    assert (
        actual["totales"]["margen"] == "120.00" and actual["totales"]["margen_porcentaje"] == "40.0"
    )
    assert sum(float(p["importe"]) for p in actual["puntos"]) == 300.0
    semanal = admin.get(
        "/api/v1/analisis/ventas?agrupar=semana&desde=" + _dias(27) + "&hasta=" + _dias(0)
    ).get_json()["data"]
    assert {p["grupo"] for p in semanal["actual"]["puntos"]} and all(
        p["etiqueta"].startswith("Sem.") for p in semanal["actual"]["puntos"]
    )
    assert semanal["actual"]["totales"]["importe_total"] == "400.00"
    assert admin.get("/api/v1/analisis/ventas?agrupar=anio").status_code == 422
    assert admin.get("/api/v1/analisis/ventas?agrupar=dia&desde=" + _dias(300)).status_code == 422


def test_participacion(admin):
    datos = admin.get("/api/v1/analisis/participacion?desde=" + _dias(6)).get_json()["data"]
    categorias = {c["categoria"]: c for c in datos["por_categoria"]}
    assert (
        categorias["Bebidas"]["importe"] == "200.00"
        and categorias["Sin categoría"]["importe"] == "100.00"
    )
    assert categorias["Bebidas"]["porcentaje"] == "66.7"
    medios = {m["metodo_pago"]: m["porcentaje"] for m in datos["por_medio_pago"]}
    assert medios == {"efectivo": "66.7", "transferencia": "33.3"}


def test_baja_rotacion_e_inventario(admin):
    datos = admin.get("/api/v1/analisis/baja-rotacion?dias=7").get_json()["data"]
    skus = [i["sku"] for i in datos["items"]]
    assert "AN-QUIETO" in skus and "AN-A" not in skus
    quieto = next(i for i in datos["items"] if i["sku"] == "AN-QUIETO")
    assert quieto["ultima_venta"] is None and quieto["valor_costo"] == "420.00"
    inventario = {
        c["categoria"]: c
        for c in admin.get("/api/v1/analisis/inventario").get_json()["data"]["categorias"]
    }
    assert (
        inventario["Bebidas"]["unidades"] == 55
        and inventario["Bebidas"]["valor_costo"] == "3300.00"
    )
    assert admin.get("/api/v1/analisis/baja-rotacion?dias=1").status_code == 422


def test_auditor_sin_costos_ni_margenes(app_an):
    auditor = _entrar(app_an, "auditora@example.com", PWD_AUDITOR)
    for ruta in (
        "/api/v1/analisis/ventas?desde=" + _dias(6),
        "/api/v1/analisis/participacion?desde=" + _dias(6),
        "/api/v1/analisis/baja-rotacion?dias=7",
        "/api/v1/analisis/inventario",
    ):
        r = auditor.get(ruta)
        assert r.status_code == 200, ruta
        assert not _claves(r.get_json()["data"]) & CLAVES_COSTO, ruta
    caja_sin_informes = _entrar(app_an, "empleado@example.com", PWD_EMPLEADO)
    assert caja_sin_informes.get("/api/v1/analisis/inventario").status_code == 403
    assert auditor.get("/analisis").status_code == 200
    assert caja_sin_informes.get("/analisis").status_code == 403


def _dias(atras: int) -> str:
    """Fecha en la zona horaria del negocio (la que configura la instalación de prueba)."""
    zona = ZoneInfo("America/Argentina/Buenos_Aires")
    return (datetime.now(zona).date() - timedelta(days=atras)).isoformat()

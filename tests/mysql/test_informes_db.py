"""Contra MySQL 8 real: cada informe se verifica contra valores calculados a mano
y contra consultas independientes sobre movimientos_stock y detalle_ventas.

Escenario (se arma por la API, como lo haría el negocio):
  Remeras:    R1 compra 1000 / venta 2000, inicial 10, mínimo 3
              R2 compra  500 / venta  900, inicial  4, mínimo 5
  Pantalones: P1 compra 3000 / venta 6000, inicial  0, mínimo 2  (+6 por compra)
              P2 compra 2000 / venta 3500, inicial  8, mínimo 0
              P3 compra  100 / venta  200, inicial  0, mínimo 1  (queda agotado)
  Sin categoría e inactivo: X, inicial 5 (no cuenta en inventario vigente)
  Ventas: V1 = R1x2 + P1x1, descuento 100, efectivo   -> 9900
          V2 = R2x3, débito                            -> 2700
          V3 = P2x2, efectivo (luego ANULADA)          -> 7000
          V4 = R1x1, crédito (la hace el empleado)     -> 2000
  Pérdida: R1 x1
Stock final: R1 6, R2 1, P1 5, P2 8, P3 0, X 5.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import cast, create_engine, literal, select, text
from sqlalchemy.dialects import mysql

from app.config import engine_options
from app.extensions import db
from app.services import informes, stock
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
V: dict[str, int] = {}
C: dict[str, int] = {}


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
def app_inf(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_inf):
    nav = Navegador(app_inf)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_inf):
    nav = Navegador(app_inf)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _ok(r, codigo=200):
    assert r.status_code == codigo, r.get_json()
    return r.get_json()["data"]


def _sql(engine, consulta, **params):
    with engine.connect() as c:
        return c.execute(text(consulta), params).all()


HOY = datetime.now(ZONA).date()


# ------------------------------------------------------------------ escenario
def test_armar_escenario(admin, empleado):
    for nombre in ("Remeras", "Pantalones"):
        C[nombre] = _ok(admin.post("/api/v1/categorias", {"nombre": nombre}), 201)["id"]
    catalogo = [
        ("R1", "Remeras", 1000, 2000, 10, 3),
        ("R2", "Remeras", 500, 900, 4, 5),
        ("P1", "Pantalones", 3000, 6000, 0, 2),
        ("P2", "Pantalones", 2000, 3500, 8, 0),
        ("P3", "Pantalones", 100, 200, 0, 1),
        ("X", None, 50, 80, 5, 0),
    ]
    for sku, categoria, compra, venta, inicial, minimo in catalogo:
        datos = _ok(
            admin.post(
                "/api/v1/productos",
                {
                    "nombre": f"Producto {sku}",
                    "categoria_id": C.get(categoria),
                    "variantes": [
                        {
                            "sku": sku,
                            "precio_compra": compra,
                            "precio_venta": venta,
                            "stock_inicial": inicial,
                            "stock_minimo": minimo,
                        }
                    ],
                },
            ),
            201,
        )
        V[sku] = datos["variantes"][0]["id"]
        if sku == "X":
            _ok(admin.patch(f"/api/v1/productos/{datos['id']}", {"activo": False}))

    proveedor = _ok(admin.post("/api/v1/proveedores", {"nombre_comercial": "Textil Norte"}), 201)[
        "id"
    ]
    _ok(
        admin.post(
            "/api/v1/compras",
            {
                "proveedor_id": proveedor,
                "items": [{"variante_id": V["P1"], "cantidad": 6, "costo_unitario": 3000}],
            },
        ),
        201,
    )

    def vender(nav, items, metodo, **extra):
        return _ok(
            nav.post("/api/v1/ventas", {"items": items, "metodo_pago": metodo, **extra}), 201
        )

    v1 = vender(
        admin,
        [{"variante_id": V["R1"], "cantidad": 2}, {"variante_id": V["P1"], "cantidad": 1}],
        "efectivo",
        descuento=100,
    )
    assert v1["total"] == "9900.00"
    vender(admin, [{"variante_id": V["R2"], "cantidad": 3}], "debito")
    v3 = vender(admin, [{"variante_id": V["P2"], "cantidad": 2}], "efectivo")
    _ok(admin.post(f"/api/v1/ventas/{v3['id']}/anular", {"motivo": "Prueba de anulación"}))
    vender(empleado, [{"variante_id": V["R1"], "cantidad": 1}], "credito")
    _ok(
        admin.post(
            "/api/v1/movimientos",
            {
                "tipo": "perdida",
                "motivo": "Rotura en depósito",
                "items": [{"variante_id": V["R1"], "cantidad": 1}],
            },
        ),
        201,
    )


def test_stock_final_del_escenario(engine_directo):
    stocks = dict(_sql(engine_directo, "SELECT sku, stock_actual FROM variantes"))
    assert stocks == {"R1": 6, "R2": 1, "P1": 5, "P2": 8, "P3": 0, "X": 5}


# ------------------------------------------------------------------ dashboard
def test_dashboard_admin(admin):
    d = _ok(admin.get("/api/v1/dashboard"))
    assert d["stock"] == {
        "productos_activos": 5,
        "variantes_activas": 5,
        "unidades_disponibles": 20,  # 6+1+5+8+0 (X está inactivo)
        "variantes_agotadas": 1,  # P3
        "variantes_stock_bajo": 1,  # R2 (1 <= 5)
        "valor_inventario_costo": "37500.00",  # 6000+500+15000+16000
    }
    ventas = d["ventas"]
    assert (ventas["cantidad_ventas"], ventas["importe_total"], ventas["unidades"]) == (
        3,
        "14600.00",
        7,
    )
    assert ventas["costo_total"] == "7500.00" and ventas["margen"] == "7100.00"
    assert ventas["ticket_promedio"] == "4866.67"
    assert ventas["variacion_importe_pct"] is None  # período anterior sin ventas
    assert len(ventas["serie"]) == 30 and ventas["serie"][-1]["fecha"] == HOY.isoformat()
    assert ventas["serie"][-1]["importe_total"] == "14600.00"
    assert [p["producto"] for p in d["mas_vendidos"]] == [
        "Producto R1",
        "Producto R2",
        "Producto P1",
    ]
    assert [a["sku"] for a in d["alertas"]["primeras"]] == ["P3", "R2"]
    assert len(d["ultimos_movimientos"]) == 5 and d["ultimos_movimientos"][0]["tipo"] == "perdida"


def test_dashboard_empleado_sin_costos_ni_movimientos(empleado):
    d = _ok(empleado.get("/api/v1/dashboard"))
    assert "valor_inventario_costo" not in d["stock"]
    assert "costo_total" not in d["ventas"] and "margen" not in d["ventas"]
    assert all("margen" not in p for p in d["mas_vendidos"])
    assert "ultimos_movimientos" not in d
    assert d["stock"]["unidades_disponibles"] == 20


# ------------------------------------------------------------------ alertas
def test_alertas(admin, empleado):
    todas = empleado.get("/api/v1/alertas").get_json()
    assert [(a["sku"], a["estado"], a["reposicion_sugerida"]) for a in todas["data"]] == [
        ("P3", "agotado", 2),  # objetivo 2 x mínimo(1) - 0
        ("R2", "bajo", 9),  # 2 x 5 - 1
    ]
    assert todas["meta"]["total"] == 2
    assert [a["sku"] for a in _ok(admin.get("/api/v1/alertas?tipo=bajo"))] == ["R2"]
    assert [
        a["sku"] for a in _ok(admin.get(f"/api/v1/alertas?categoria_id={C['Pantalones']}"))
    ] == ["P3"]
    assert admin.get("/api/v1/alertas?tipo=raro").status_code == 422


# ------------------------------------------------------------------ informes
def test_informe_inventario(admin, engine_directo):
    r = admin.get("/api/v1/informes/inventario?por_pagina=100").get_json()
    assert r["totales"] == {
        "variantes": 5,
        "unidades": 20,
        "valor_venta": "70900.00",
        "valor_costo": "37500.00",
        "margen_potencial": "33400.00",
    }
    filas = {f["sku"]: f for f in r["data"]}
    assert set(filas) == {"R1", "R2", "P1", "P2", "P3"}
    assert filas["P1"]["valor_costo"] == "15000.00" and filas["P1"]["valor_venta"] == "30000.00"
    # Contra la base: stock = suma de movimientos para cada fila del informe
    libro = dict(
        _sql(
            engine_directo,
            "SELECT variante_id, SUM(signo*cantidad) FROM movimientos_stock GROUP BY variante_id",
        )
    )
    assert all(int(libro.get(f["variante_id"], 0)) == f["stock_actual"] for f in r["data"])

    remeras = admin.get(f"/api/v1/informes/inventario?categoria_id={C['Remeras']}").get_json()
    assert remeras["totales"]["unidades"] == 7 and remeras["totales"]["valor_costo"] == "6500.00"
    con_inactivos = admin.get("/api/v1/informes/inventario?incluir_inactivos=1").get_json()
    assert con_inactivos["totales"]["unidades"] == 25


def test_informe_movimientos_cuadra_con_el_libro(admin, engine_directo):
    r = admin.get(f"/api/v1/informes/movimientos?desde={HOY}&hasta={HOY}&por_pagina=100").get_json()
    por_tipo = {t["tipo"]: (t["movimientos"], t["unidades"]) for t in r["resumen"]["por_tipo"]}
    assert por_tipo == {
        "stock_inicial": (4, 27),  # R1 10, R2 4, P2 8, X 5 (P1 y P3 nacen en 0)
        "entrada_compra": (1, 6),
        "salida_venta": (5, 9),
        "anulacion_venta": (1, 2),
        "perdida": (1, 1),
    }
    assert r["resumen"]["totales"] == {"unidades_entrada": 35, "unidades_salida": 10, "neto": 25}
    # Independiente: lo mismo directo de movimientos_stock
    esperado = {
        t: (int(n), int(u))
        for t, n, u in _sql(
            engine_directo,
            "SELECT tipo, COUNT(*), SUM(cantidad) FROM movimientos_stock GROUP BY tipo",
        )
    }
    assert por_tipo == esperado
    por_variante = {f["sku"]: f for f in r["data"]}
    assert (
        por_variante["R1"]["unidades_entrada"],
        por_variante["R1"]["unidades_salida"],
        por_variante["R1"]["neto"],
    ) == (10, 4, 6)

    pantalones = admin.get(
        f"/api/v1/informes/movimientos?categoria_id={C['Pantalones']}"
    ).get_json()
    assert pantalones["resumen"]["totales"]["neto"] == 13  # P1 5 + P2 8 + P3 0

    manana = HOY + timedelta(days=1)
    vacio = admin.get(f"/api/v1/informes/movimientos?desde={manana}&hasta={manana}").get_json()
    assert vacio["resumen"]["totales"]["neto"] == 0 and vacio["data"] == []


def test_informe_ventas(admin, engine_directo, cuentas):
    r = _ok(admin.get(f"/api/v1/informes/ventas?desde={HOY}&hasta={HOY}"))
    assert r["totales"] == {
        "cantidad_ventas": 3,
        "unidades": 7,
        "importe_total": "14600.00",
        "descuentos": "100.00",
        "ticket_promedio": "4866.67",
        "costo_total": "7500.00",
        "margen": "7100.00",
    }
    assert r["anuladas"] == {"cantidad_ventas": 1, "importe_total": "7000.00"}
    # Independiente: ventas confirmadas directo de la base
    (total_bd,) = _sql(engine_directo, "SELECT SUM(total) FROM ventas WHERE estado='confirmada'")[0]
    (costo_bd,) = _sql(
        engine_directo,
        "SELECT SUM(d.costo_unitario*d.cantidad) FROM detalle_ventas d "
        "JOIN ventas v ON v.id=d.venta_id WHERE v.estado='confirmada'",
    )[0]
    assert (
        Decimal(r["totales"]["importe_total"]) == total_bd
        and Decimal(r["totales"]["costo_total"]) == costo_bd
    )

    por_medio = {
        g["grupo"]: g["importe_total"]
        for g in _ok(admin.get("/api/v1/informes/ventas?agrupar=metodo_pago"))["serie"]
    }
    assert por_medio == {"efectivo": "9900.00", "debito": "2700.00", "credito": "2000.00"}

    por_usuario = {
        g["etiqueta"]: g["cantidad_ventas"]
        for g in _ok(admin.get("/api/v1/informes/ventas?agrupar=usuario"))["serie"]
    }
    assert por_usuario == {"Responsable Prueba": 2, "Cajero Prueba": 1}

    remeras = _ok(admin.get(f"/api/v1/informes/ventas?categoria_id={C['Remeras']}"))["totales"]
    assert (
        remeras["cantidad_ventas"],
        remeras["unidades"],
        remeras["importe_total"],
        remeras["costo_total"],
    ) == (3, 6, "8700.00", "4500.00")
    pantalones = _ok(admin.get(f"/api/v1/informes/ventas?categoria_id={C['Pantalones']}"))[
        "totales"
    ]
    assert (pantalones["cantidad_ventas"], pantalones["unidades"], pantalones["importe_total"]) == (
        1,
        1,
        "6000.00",
    )

    por_mes = _ok(admin.get(f"/api/v1/informes/ventas?agrupar=mes&desde={HOY}&hasta={HOY}"))[
        "serie"
    ]
    assert (
        por_mes == [{**por_mes[0], "grupo": HOY.strftime("%Y-%m")}]
        and por_mes[0]["importe_total"] == "14600.00"
    )

    manana = HOY + timedelta(days=1)
    assert (
        _ok(admin.get(f"/api/v1/informes/ventas?desde={manana}&hasta={manana}"))["totales"][
            "cantidad_ventas"
        ]
        == 0
    )


def test_informe_mas_vendidos(admin, engine_directo):
    por_unidades = _ok(admin.get("/api/v1/informes/mas-vendidos"))["productos"]
    assert [(p["producto"], p["unidades"], p["importe"], p["ventas"]) for p in por_unidades] == [
        ("Producto R1", 3, "6000.00", 2),
        ("Producto R2", 3, "2700.00", 1),
        ("Producto P1", 1, "6000.00", 1),
    ]  # P2 no aparece: su única venta fue anulada
    assert [p["margen"] for p in por_unidades] == ["3000.00", "1200.00", "3000.00"]
    por_importe = _ok(admin.get("/api/v1/informes/mas-vendidos?por=importe&limite=2"))["productos"]
    assert [p["producto"] for p in por_importe] == ["Producto R1", "Producto P1"]
    esperado = dict(
        _sql(
            engine_directo,
            "SELECT va.sku, SUM(d.cantidad) FROM detalle_ventas d JOIN ventas v ON v.id=d.venta_id "
            "JOIN variantes va ON va.id=d.variante_id WHERE v.estado='confirmada' GROUP BY va.sku",
        )
    )
    assert {k: int(v) for k, v in esperado.items()} == {"R1": 3, "R2": 3, "P1": 1}
    solo_pantalones = _ok(
        admin.get(f"/api/v1/informes/mas-vendidos?categoria_id={C['Pantalones']}")
    )["productos"]
    assert [p["producto"] for p in solo_pantalones] == ["Producto P1"]


def test_informe_valor_inventario(admin):
    r = _ok(admin.get("/api/v1/informes/valor-inventario"))
    categorias = {
        c["categoria"]: (c["unidades"], c["valor_costo"], c["valor_venta"]) for c in r["categorias"]
    }
    assert categorias == {
        "Pantalones": (13, "31000.00", "58000.00"),
        "Remeras": (7, "6500.00", "12900.00"),
    }
    assert r["totales"] == {
        "unidades": 20,
        "valor_costo": "37500.00",
        "valor_venta": "70900.00",
        "margen_potencial": "33400.00",
    }
    # Reconstrucción desde el libro: al cierre de hoy coincide con el stock actual; ayer, todo era 0
    assert _ok(admin.get(f"/api/v1/informes/valor-inventario?al={HOY}"))["totales"] == r["totales"]
    ayer = _ok(admin.get(f"/api/v1/informes/valor-inventario?al={HOY - timedelta(days=1)}"))
    assert ayer["totales"]["unidades"] == 0
    assert (
        admin.get(f"/api/v1/informes/valor-inventario?al={HOY + timedelta(days=1)}").status_code
        == 422
    )


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/informes/inventario",
        "/api/v1/informes/movimientos",
        "/api/v1/informes/ventas",
        "/api/v1/informes/mas-vendidos",
        "/api/v1/informes/valor-inventario",
    ],
)
def test_empleado_no_accede_a_informes(empleado, url):
    assert empleado.get(url).status_code == 403


@pytest.mark.parametrize(
    "query",
    [
        "desde=2026-02-10&hasta=2026-02-01",
        "desde=1990-01-01",
        "agrupar=semana",
        "categoria_id=999999",
        "desde=ayer",
    ],
)
def test_parametros_invalidos(admin, query):
    assert admin.get(f"/api/v1/informes/ventas?{query}").status_code == 422


@pytest.mark.parametrize(
    ("zona", "desde", "hasta"),
    [
        ("America/Argentina/Buenos_Aires", date(2026, 11, 22), date(2026, 12, 2)),
        ("Europe/Madrid", date(2026, 3, 27), date(2026, 3, 31)),  # un día de 23 horas
        ("Europe/Madrid", date(2026, 10, 23), date(2026, 10, 27)),  # un día de 25 horas
        ("Australia/Lord_Howe", date(2026, 4, 3), date(2026, 4, 7)),  # cambio de media hora
    ],
)
def test_la_base_asigna_cada_fecha_a_su_dia_local(engine_directo, zona, desde, hasta):
    """El día que calcula MySQL es el mismo que calcula Python, incluso al cambiar la hora."""
    zona = ZoneInfo(zona)
    inicio, fin = stock.rango_utc(desde, hasta, zona)
    momentos = [
        inicio + timedelta(minutes=n)
        for n in range(0, int((fin - inicio).total_seconds() // 60), 30)
    ]
    momentos += [m - timedelta(seconds=1) for m in momentos[1:]] + [fin - timedelta(seconds=1)]
    with engine_directo.connect() as conexion:
        for utc in momentos:
            fecha = cast(literal(utc), mysql.DATETIME(fsp=6))
            dia = conexion.scalar(select(informes.dia_local(fecha, desde, hasta, zona)))
            assert str(dia) == informes.a_local(utc, zona).date().isoformat(), utc

"""Contra MySQL 8 real: ventas (totales del servidor, stock, numeración sin huecos,
anulación compensatoria), proveedores y compras con entradas de stock."""

from __future__ import annotations

import re
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
V: dict[str, int] = {}  # sku -> variante_id
P: dict[str, int] = {}  # nombre -> proveedor_id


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
def app_op(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_op):
    nav = Navegador(app_op)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_op):
    nav = Navegador(app_op)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _uno(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).scalar()


def _stock(engine, sku):
    return _uno(engine, "SELECT stock_actual FROM variantes WHERE sku=:s", s=sku)


def _vender(nav, items, metodo="efectivo", **extra):
    return nav.post("/api/v1/ventas", {"items": items, "metodo_pago": metodo, **extra})


def test_preparar_catalogo(admin):
    for sku, compra, venta, stock in (
        ("VEN-A", "1000.00", "1999.99", 10),
        ("VEN-B", "500", "850.50", 5),
        ("VEN-C", "100", "300", 3),
    ):
        r = admin.post(
            "/api/v1/productos",
            {
                "nombre": f"Producto {sku}",
                "variantes": [
                    {
                        "sku": sku,
                        "precio_compra": compra,
                        "precio_venta": venta,
                        "stock_inicial": stock,
                    }
                ],
            },
        )
        assert r.status_code == 201, r.get_json()
        V[sku] = r.get_json()["data"]["variantes"][0]["id"]


# ------------------------------------------------------------------ ventas
def test_venta_con_varios_items_calcula_en_el_servidor(admin, cuentas, engine_directo):
    r = _vender(
        admin,
        [{"variante_id": V["VEN-A"], "cantidad": 2}, {"variante_id": V["VEN-B"], "cantidad": 3}],
        "debito",
        descuento="51.48",
        cliente_nombre="Cliente Mostrador",
    )
    assert r.status_code == 201, r.get_json()
    venta = r.get_json()["data"]
    # 2 x 1999.99 + 3 x 850.50 = 3999.98 + 2551.50 = 6551.48 ; - 51.48 = 6500.00
    assert (venta["subtotal"], venta["descuento"], venta["total"]) == (
        "6551.48",
        "51.48",
        "6500.00",
    )
    assert (
        venta["numero"] == 1
        and venta["comprobante"] == "V-00000001"
        and venta["estado"] == "confirmada"
    )
    assert venta["costo_total"] == "3500.00" and venta["margen"] == "3000.00"  # admin ve costos
    assert (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-B")) == (8, 2)
    with engine_directo.connect() as c:
        movs = c.execute(
            text(
                "SELECT tipo, cantidad, referencia_tipo, referencia_id, usuario_id FROM movimientos_stock "
                "WHERE referencia_tipo='venta' ORDER BY variante_id"
            )
        ).all()
    assert [tuple(m) for m in movs] == [
        ("salida_venta", 2, "venta", venta["id"], cuentas["admin"]),
        ("salida_venta", 3, "venta", venta["id"], cuentas["admin"]),
    ]


@pytest.mark.parametrize(
    ("extra", "campo"),
    [
        ({"total": "1.00"}, "total"),
        ({"descuento": "10.999"}, "descuento"),
        ({"metodo_pago": "bitcoin"}, "metodo_pago"),
    ],
)
def test_cliente_no_impone_precios_ni_totales(admin, extra, campo):
    cuerpo = {
        "items": [{"variante_id": V["VEN-A"], "cantidad": 1}],
        "metodo_pago": "efectivo",
        **extra,
    }
    r = admin.post("/api/v1/ventas", cuerpo)
    assert r.status_code == 422 and campo in r.get_json()["error"]["details"]["campos"]
    r = admin.post(
        "/api/v1/ventas",
        {
            "items": [{"variante_id": V["VEN-A"], "cantidad": 1, "precio_unitario": 1}],
            "metodo_pago": "efectivo",
        },
    )
    assert r.status_code == 422


@pytest.mark.parametrize("cantidad", [0, -1, 2.5, "3", True, None])
def test_cantidades_que_no_se_registran(admin, engine_directo, cantidad):
    antes = _stock(engine_directo, "VEN-C")
    item = {"variante_id": V["VEN-C"], "cantidad": cantidad}
    compra = {"proveedor_id": 1, "items": [{**item, "costo_unitario": "1.00"}]}
    for ruta, cuerpo in (
        ("ventas", {"items": [item], "metodo_pago": "efectivo"}),
        ("ventas/cotizar", {"items": [item]}),
        ("pedidos", {"items": [item]}),
        ("compras", compra),
    ):
        r = admin.post(f"/api/v1/{ruta}", cuerpo)
        assert r.status_code == 422, (ruta, r.get_json())
        assert "cantidad" in r.get_json()["error"]["details"]["campos"]["items"]["0"], ruta
    assert _stock(engine_directo, "VEN-C") == antes


def test_descuento_mayor_al_subtotal(admin):
    r = _vender(admin, [{"variante_id": V["VEN-C"], "cantidad": 1}], descuento="300.01")
    assert r.status_code == 422 and "descuento" in r.get_json()["error"]["details"]["campos"]


def test_total_esperado_detecta_cambio_de_precio(admin, engine_directo):
    r = _vender(admin, [{"variante_id": V["VEN-C"], "cantidad": 1}], total_esperado="250.00")
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "total_cambio"
    assert _stock(engine_directo, "VEN-C") == 3


def test_stock_insuficiente_no_vende_ni_consume_numero(admin, engine_directo):
    r = _vender(
        admin,
        [{"variante_id": V["VEN-A"], "cantidad": 1}, {"variante_id": V["VEN-C"], "cantidad": 4}],
    )
    assert r.status_code == 409
    error = r.get_json()["error"]
    assert error["code"] == "stock_insuficiente"
    assert error["details"]["items"] == [
        {
            "indice": 1,
            "variante_id": V["VEN-C"],
            "sku": "VEN-C",
            "stock": 3,
            "reservado": 0,  # pedidos reservados (migración 0003)
            "disponible": 3,
            "solicitado": 4,
        }
    ]
    assert (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-C")) == (8, 3)
    r = _vender(admin, [{"variante_id": V["VEN-C"], "cantidad": 1}])
    assert r.status_code == 201 and r.get_json()["data"]["numero"] == 2  # sin hueco


def test_no_se_venden_productos_desactivados(admin):
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": "Discontinuado",
            "variantes": [
                {"sku": "VEN-X", "precio_compra": 1, "precio_venta": 2, "stock_inicial": 5}
            ],
        },
    )
    producto, variante = r.get_json()["data"]["id"], r.get_json()["data"]["variantes"][0]["id"]
    admin.patch(f"/api/v1/productos/{producto}", {"activo": False})
    r = _vender(admin, [{"variante_id": variante, "cantidad": 1}])
    assert (
        r.status_code == 422
        and "variante_id" in r.get_json()["error"]["details"]["campos"]["items"]["0"]
    )


def test_venta_idempotente(admin, engine_directo):
    clave = str(uuid.uuid4())
    cuerpo = {"items": [{"variante_id": V["VEN-A"], "cantidad": 1}], "metodo_pago": "efectivo"}
    r1 = admin.post("/api/v1/ventas", cuerpo, clave=clave)
    r2 = admin.post("/api/v1/ventas", cuerpo, clave=clave)
    assert r1.status_code == r2.status_code == 201 and r2.headers["Idempotent-Replayed"] == "true"
    assert r1.get_json()["data"]["numero"] == r2.get_json()["data"]["numero"]
    assert (
        _uno(engine_directo, "SELECT COUNT(*) FROM ventas WHERE clave_idempotencia=:c", c=clave)
        == 1
    )
    assert _stock(engine_directo, "VEN-A") == 7
    r3 = admin.post("/api/v1/ventas", {**cuerpo, "metodo_pago": "credito"}, clave=clave)
    assert r3.status_code == 409
    r4 = admin.post("/api/v1/ventas", cuerpo, clave="no-es-un-uuid-pero-largo")
    assert r4.status_code == 422 and r4.get_json()["error"]["code"] == "clave_idempotencia_invalida"


def test_empleado_vende_sin_ver_costos_y_no_anula(empleado, cuentas, engine_directo):
    r = _vender(empleado, [{"variante_id": V["VEN-B"], "cantidad": 1}], "transferencia")
    assert r.status_code == 201
    venta = r.get_json()["data"]
    assert "costo_total" not in venta and "margen" not in venta
    assert all("costo_unitario" not in i for i in venta["items"])
    assert venta["usuario"]["id"] == cuentas["empleado"]
    detalle = empleado.get(f"/api/v1/ventas/{venta['id']}").get_json()["data"]
    assert "costo_total" not in detalle
    r = empleado.post(f"/api/v1/ventas/{venta['id']}/anular", {"motivo": "Error de carga"})
    assert r.status_code == 403


def test_anulacion_compensa_stock_sin_borrar(admin, cuentas, engine_directo):
    venta = _uno(engine_directo, "SELECT id FROM ventas WHERE numero=1")
    antes = (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-B"))
    r = admin.post(f"/api/v1/ventas/{venta}/anular", {"motivo": "ab"})
    assert r.status_code == 422  # motivo obligatorio y con contenido
    r = admin.post(f"/api/v1/ventas/{venta}/anular", {"motivo": "Cliente desistió de la compra"})
    assert r.status_code == 200, r.get_json()
    datos = r.get_json()["data"]
    assert (
        datos["estado"] == "anulada"
        and datos["anulacion"]["motivo"] == "Cliente desistió de la compra"
    )
    assert datos["anulacion"]["por"]["id"] == cuentas["admin"]
    assert (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-B")) == (
        antes[0] + 2,
        antes[1] + 3,
    )
    with engine_directo.connect() as c:
        compensatorios = c.execute(
            text(
                "SELECT tipo, cantidad FROM movimientos_stock WHERE referencia_tipo='venta' AND referencia_id=:v ORDER BY id"
            ),
            {"v": venta},
        ).all()
    assert [tuple(m) for m in compensatorios] == [
        ("salida_venta", 2),
        ("salida_venta", 3),
        ("anulacion_venta", 2),
        ("anulacion_venta", 3),
    ]
    assert (
        _uno(engine_directo, "SELECT COUNT(*) FROM detalle_ventas WHERE venta_id=:v", v=venta) == 2
    )  # no se borró nada

    r = admin.post(f"/api/v1/ventas/{venta}/anular", {"motivo": "Otra vez"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "venta_ya_anulada"


def test_numeracion_sin_huecos_con_ventas_simultaneas(app_op, admin, engine_directo):
    admin.post(
        "/api/v1/movimientos/conteo",
        {"variante_id": V["VEN-C"], "cantidad_contada": 3, "motivo": "Preparación"},
    )
    numero_previo = _uno(engine_directo, "SELECT MAX(numero) FROM ventas")
    navs = [Navegador(app_op) for _ in range(6)]
    for nav in navs:
        nav.login("admin@example.com", PWD_ADMIN)
    respuestas = [None] * len(navs)

    def vender(i):
        respuestas[i] = _vender(navs[i], [{"variante_id": V["VEN-C"], "cantidad": 1}])

    hilos = [threading.Thread(target=vender, args=(i,)) for i in range(len(navs))]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)

    codigos = sorted(r.status_code for r in respuestas)
    assert codigos == [201, 201, 201, 409, 409, 409]
    assert _stock(engine_directo, "VEN-C") == 0
    numeros = sorted(r.get_json()["data"]["numero"] for r in respuestas if r.status_code == 201)
    assert numeros == [numero_previo + 1, numero_previo + 2, numero_previo + 3]
    with engine_directo.connect() as c:
        todos = [f[0] for f in c.execute(text("SELECT numero FROM ventas ORDER BY numero"))]
    assert todos == list(range(1, len(todos) + 1))  # 1..N sin huecos ni duplicados


def test_listado_de_ventas(admin, empleado):
    r = admin.get("/api/v1/ventas?estado=anulada")
    assert r.status_code == 200 and [v["numero"] for v in r.get_json()["data"]] == [1]
    r = admin.get("/api/v1/ventas?metodo_pago=transferencia").get_json()
    assert r["meta"]["total"] == 1
    r = empleado.get("/api/v1/ventas?por_pagina=2").get_json()
    assert len(r["data"]) == 2 and r["data"][0]["numero"] > r["data"][1]["numero"]
    assert admin.get("/api/v1/ventas?q=Mostrador").get_json()["meta"]["total"] == 1
    assert admin.get("/api/v1/ventas?estado=borrada").status_code == 422


# ------------------------------------------------------------------ proveedores
def test_proveedores_alta_validaciones_y_permisos(admin, empleado):
    r = admin.post(
        "/api/v1/proveedores",
        {"nombre_comercial": "ModaMax", "cuit": "20-12345678-6", "email": "Ventas@ModaMax.example"},
    )
    assert r.status_code == 201, r.get_json()
    datos = r.get_json()["data"]
    assert datos["cuit"] == "20123456786" and datos["email"] == "ventas@modamax.example"
    P["ModaMax"] = datos["id"]

    assert (
        "cuit"
        in admin.post(
            "/api/v1/proveedores", {"nombre_comercial": "Otro", "cuit": "20123456789"}
        ).get_json()["error"]["details"]["campos"]
    )
    assert (
        "cuit"
        in admin.post(
            "/api/v1/proveedores", {"nombre_comercial": "Clon", "cuit": "20123456786"}
        ).get_json()["error"]["details"]["campos"]
    )
    r = admin.post("/api/v1/proveedores", {"nombre_comercial": "Textil Sur"})
    P["Textil Sur"] = r.get_json()["data"]["id"]

    assert empleado.post("/api/v1/proveedores", {"nombre_comercial": "X"}).status_code == 403
    assert empleado.get("/api/v1/proveedores").status_code == 200
    detalle = empleado.get(f"/api/v1/proveedores/{P['ModaMax']}").get_json()["data"]
    assert "compras" not in detalle  # el empleado no ve montos de compras


def test_asociar_y_desasociar_productos(admin, engine_directo):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='VEN-A'")
    r = admin.post(
        f"/api/v1/proveedores/{P['Textil Sur']}/productos",
        {"producto_id": producto, "codigo_proveedor": "TS-001"},
    )
    assert (
        r.status_code == 200
        and r.get_json()["data"]["productos"][0]["codigo_proveedor"] == "TS-001"
    )
    r = admin.delete(f"/api/v1/proveedores/{P['Textil Sur']}/productos/{producto}")
    assert r.status_code == 200 and r.get_json()["data"]["productos"] == []


# ------------------------------------------------------------------ compras
def test_compra_genera_entradas_y_asocia_productos(admin, cuentas, engine_directo):
    antes = (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-C"))
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": P["ModaMax"],
            "nro_comprobante": "A-0001-00001234",
            "items": [
                {"variante_id": V["VEN-A"], "cantidad": 10, "costo_unitario": "1100.00"},
                {"variante_id": V["VEN-C"], "cantidad": 4, "costo_unitario": "99.90"},
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    compra = r.get_json()["data"]
    assert compra["numero"] == 1 and compra["total"] == "11399.60"  # 11000 + 399.60
    assert (_stock(engine_directo, "VEN-A"), _stock(engine_directo, "VEN-C")) == (
        antes[0] + 10,
        antes[1] + 4,
    )
    with engine_directo.connect() as c:
        entradas = c.execute(
            text(
                "SELECT tipo, cantidad, usuario_id FROM movimientos_stock WHERE referencia_tipo='compra' AND referencia_id=:c"
            ),
            {"c": compra["id"]},
        ).all()
    assert sorted(tuple(e) for e in entradas) == [
        ("entrada_compra", 4, cuentas["admin"]),
        ("entrada_compra", 10, cuentas["admin"]),
    ]
    asociados = admin.get(f"/api/v1/proveedores/{P['ModaMax']}").get_json()["data"]
    assert len(asociados["productos"]) == 2 and asociados["compras"]["cantidad"] == 1
    assert (
        _uno(engine_directo, "SELECT precio_compra FROM variantes WHERE sku='VEN-A'") == 1000
    )  # sin actualizar costos


def test_comprobante_no_se_carga_dos_veces(admin, engine_directo):
    cuerpo = {
        "proveedor_id": P["ModaMax"],
        "nro_comprobante": "A-0001-00001234",
        "items": [{"variante_id": V["VEN-A"], "cantidad": 1, "costo_unitario": 1}],
    }
    r = admin.post("/api/v1/compras", cuerpo)
    assert r.status_code == 422
    aviso = r.get_json()["error"]["details"]["campos"]["nro_comprobante"][0]
    assert re.search(r"en la compra C-\d{8}\.$", aviso), aviso
    r = admin.post(
        "/api/v1/compras", {**cuerpo, "proveedor_id": P["Textil Sur"]}
    )  # otro proveedor: válido
    assert r.status_code == 201


def test_actualizar_costos_solo_admin(admin, empleado, engine_directo):
    cuerpo = {
        "proveedor_id": P["ModaMax"],
        "actualizar_costos": True,
        "items": [{"variante_id": V["VEN-B"], "cantidad": 2, "costo_unitario": "520.00"}],
    }
    assert empleado.post("/api/v1/compras", cuerpo).status_code == 403
    r = admin.post("/api/v1/compras", cuerpo)
    assert r.status_code == 201
    assert (
        str(_uno(engine_directo, "SELECT precio_compra FROM variantes WHERE sku='VEN-B'"))
        == "520.00"
    )
    despues = _uno(
        engine_directo,
        "SELECT datos_despues FROM auditoria WHERE accion='compra.crear' ORDER BY id DESC LIMIT 1",
    )
    assert "costos_actualizados" in despues and "500.00" in despues


def test_empleado_registra_compra_sin_ver_costos(empleado, cuentas, engine_directo):
    r = empleado.post(
        "/api/v1/compras",
        {
            "proveedor_id": P["ModaMax"],
            "nro_comprobante": "B-77",
            "items": [{"variante_id": V["VEN-B"], "cantidad": 1, "costo_unitario": "500"}],
        },
    )
    assert r.status_code == 201
    datos = r.get_json()["data"]
    assert "total" not in datos and "items" in datos and isinstance(datos["items"], int)
    assert (
        _uno(engine_directo, "SELECT usuario_id FROM compras WHERE id=:c", c=datos["id"])
        == cuentas["empleado"]
    )
    assert empleado.get("/api/v1/compras").status_code == 403
    assert empleado.get(f"/api/v1/compras/{datos['id']}").status_code == 403


def test_proveedor_inactivo_y_variante_inexistente(admin):
    admin.patch(f"/api/v1/proveedores/{P['Textil Sur']}", {"activo": False})
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": P["Textil Sur"],
            "items": [{"variante_id": V["VEN-A"], "cantidad": 1, "costo_unitario": 1}],
        },
    )
    assert r.status_code == 422 and "proveedor_id" in r.get_json()["error"]["details"]["campos"]
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": P["ModaMax"],
            "items": [{"variante_id": 999999, "cantidad": 1, "costo_unitario": 1}],
        },
    )
    assert r.status_code == 422


def test_listado_y_detalle_de_compras(admin):
    r = admin.get(f"/api/v1/compras?proveedor_id={P['ModaMax']}").get_json()
    assert r["meta"]["total"] == 3 and all(c["proveedor"]["id"] == P["ModaMax"] for c in r["data"])
    detalle = admin.get(f"/api/v1/compras/{r['data'][-1]['id']}").get_json()["data"]
    assert detalle["nro_comprobante"] == "A-0001-00001234" and len(detalle["items"]) == 2
    assert {i["costo_unitario"] for i in detalle["items"]} == {"1100.00", "99.90"}


def test_conciliacion_y_numeracion_final(admin, engine_directo):
    with engine_directo.connect() as c:
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}
        compras_numeros = [
            f[0] for f in c.execute(text("SELECT numero FROM compras ORDER BY numero"))
        ]
    assert compras_numeros == list(range(1, len(compras_numeros) + 1))
    assert admin.get("/api/v1/stock/conciliacion").get_json()["data"]["ok"] is True


def test_comprobante_de_una_compra_anulada_explica_como_volver_a_cargarlo(admin):
    cuerpo = {
        "proveedor_id": P["ModaMax"],
        "nro_comprobante": "A-0009",
        "items": [{"variante_id": V["VEN-A"], "cantidad": 1, "costo_unitario": 1}],
    }
    compra = admin.post("/api/v1/compras", cuerpo).get_json()["data"]["id"]
    assert (
        admin.post(f"/api/v1/compras/{compra}/anular", {"motivo": "Mal cargada"}).status_code == 200
    )
    r = admin.post("/api/v1/compras", cuerpo)
    assert r.status_code == 422
    assert "«A-0009 bis»" in r.get_json()["error"]["details"]["campos"]["nro_comprobante"][0]
    r = admin.post("/api/v1/compras", {**cuerpo, "nro_comprobante": "A-0009 bis"})
    assert r.status_code == 201
    anular = f"/api/v1/compras/{r.get_json()['data']['id']}/anular"
    assert admin.post(anular, {"motivo": "Fin de la prueba"}).status_code == 200

"""Operativa mayorista contra MySQL 8 real (migración 0003): presentaciones con factor exacto,
listas de precios con escalas, pedidos con reserva y conversión, cuenta corriente con
cobros e imputaciones, permisos y ocultamiento de costos, e inmutabilidad en la base."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
PWD_CAJA = "mostrador del centro sereno 2026"
CUIT_VALIDO = "20-12345678-6"
CLAVES_COSTO = ("precio_compra", "costo", "margen")
X: dict[str, int] = {}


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
def app_may(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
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
def admin(app_may):
    return _entrar(app_may, "admin@example.com", PWD_ADMIN)


@pytest.fixture
def empleado(app_may):
    return _entrar(app_may, "empleado@example.com", PWD_EMPLEADO)


def _uno(engine, sql, **p):
    with engine.connect() as c:
        return c.execute(text(sql), p).scalar()


def _stock(engine, vid):
    return _uno(engine, "SELECT stock_actual FROM variantes WHERE id=:v", v=vid)


def _sin_costos(datos):
    texto = str(datos)
    return not any(f"'{clave}" in texto for clave in CLAVES_COSTO)


# ------------------------------------------------------------------ preparación
def test_catalogo(admin):
    r = admin.post(
        "/api/v1/productos",
        {"nombre": "Gaseosa 500 ml", "variantes": [{"sku": "GAS-500", "codigo_barras": "7790000000017",
          "precio_compra": "300.00", "precio_venta": "100.00", "stock_inicial": 0}]},
    )  # fmt: skip
    assert r.status_code == 201, r.get_json()
    X["v"] = r.get_json()["data"]["variantes"][0]["id"]
    X["proveedor"] = admin.post(
        "/api/v1/proveedores", {"nombre_comercial": "Embotelladora"}
    ).get_json()["data"]["id"]
    r = admin.post(
        "/api/v1/usuarios",
        {"nombre": "Cajera", "email": "caja@example.com", "rol": "caja", "password": PWD_CAJA},
    )
    assert r.status_code == 201, r.get_json()


# ------------------------------------------------------------------ presentaciones
def test_presentaciones_con_factor_exacto(admin, empleado, engine_directo):
    r = admin.post(f"/api/v1/variantes/{X['v']}/presentaciones", {"nombre": "Pack x6", "factor": 6})
    assert r.status_code == 201, r.get_json()
    X["pack"] = r.get_json()["data"]["id"]
    r = admin.post(
        f"/api/v1/variantes/{X['v']}/presentaciones",
        {"nombre": "Caja x24", "factor": 24, "codigo_barras": "17790000000014"},
    )
    X["caja"] = r.get_json()["data"]["id"]
    # código de barras ya usado por la variante, factor inválido y permiso
    r = admin.post(
        f"/api/v1/variantes/{X['v']}/presentaciones",
        {"nombre": "Otra", "factor": 2, "codigo_barras": "7790000000017"},
    )
    assert r.status_code == 422
    assert (
        admin.post(
            f"/api/v1/variantes/{X['v']}/presentaciones", {"nombre": "Uno", "factor": 1}
        ).status_code
        == 422
    )
    assert (
        empleado.post(
            f"/api/v1/variantes/{X['v']}/presentaciones", {"nombre": "x", "factor": 2}
        ).status_code
        == 403
    )
    nombres = [
        p["nombre"]
        for p in empleado.get(f"/api/v1/variantes/{X['v']}/presentaciones").get_json()["data"]
    ]
    assert nombres == ["Pack x6", "Caja x24"]

    # Compra de 10 cajas (240 unidades) con costo por unidad base: subtotal exacto.
    r = admin.post(
        "/api/v1/compras",
        {"proveedor_id": X["proveedor"], "items": [
            {"variante_id": X["v"], "presentacion_id": X["caja"], "cantidad_presentacion": 10, "costo_unitario": "33.33"}
        ]},
    )  # fmt: skip
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["data"]["total"] == "7999.20"  # 240 x 33,33
    assert _stock(engine_directo, X["v"]) == 240
    fila = _uno(
        engine_directo,
        "SELECT CONCAT(cantidad, '=', cantidad_presentacion, 'x', factor) FROM detalle_compras",
    )
    assert fila == "240=10x24"


def test_venta_por_presentacion(admin, engine_directo):
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": X["v"], "presentacion_id": X["pack"], "cantidad_presentacion": 2}],
         "metodo_pago": "efectivo"},
    )  # fmt: skip
    assert r.status_code == 201, r.get_json()
    item = r.get_json()["data"]["items"][0]
    assert (item["cantidad"], item["presentacion"]["nombre"], item["presentacion"]["cantidad"]) == (
        12,
        "Pack x6",
        2,
    )
    assert r.get_json()["data"]["total"] == "1200.00"
    assert _stock(engine_directo, X["v"]) == 228
    # forma ambigua o presentación ajena
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": X["v"], "cantidad": 1, "presentacion_id": X["pack"], "cantidad_presentacion": 1}],
         "metodo_pago": "efectivo"},
    )  # fmt: skip
    assert r.status_code == 422


# ------------------------------------------------------------------ listas y escalas
def test_listas_y_escalas(admin, empleado):
    r = admin.post("/api/v1/listas-precios", {"nombre": "Mayorista", "descripcion": "Comercios"})
    assert r.status_code == 201, r.get_json()
    X["lista"] = r.get_json()["data"]["id"]
    for minima, precio in ((1, "90.00"), (24, "80.00"), (120, "75.50")):
        r = admin.put(f"/api/v1/listas-precios/{X['lista']}/escalas",
                      {"variante_id": X["v"], "cantidad_minima": minima, "precio": precio})  # fmt: skip
        assert r.status_code == 200, r.get_json()
    # reemplazar una escala existente
    admin.put(
        f"/api/v1/listas-precios/{X['lista']}/escalas",
        {"variante_id": X["v"], "cantidad_minima": 24, "precio": "79.90"},
    )
    escalas = admin.get(f"/api/v1/listas-precios/{X['lista']}/escalas").get_json()["data"][
        "escalas"
    ]
    assert [(e["cantidad_minima"], e["precio"]) for e in escalas] == [
        (1, "90.00"),
        (24, "79.90"),
        (120, "75.50"),
    ]
    assert (
        empleado.put(
            f"/api/v1/listas-precios/{X['lista']}/escalas",
            {"variante_id": X["v"], "precio": "1.00"},
        ).status_code
        == 403
    )
    assert (
        admin.put(
            f"/api/v1/listas-precios/{X['lista']}/escalas", {"variante_id": X["v"], "precio": "1e3"}
        ).status_code
        == 422
    )


def test_clientes_con_lista_y_cuit(admin, empleado):
    r = admin.post("/api/v1/clientes", {"nombre": "Almacén Norte", "cuit": "20-12345678-0"})
    assert r.status_code == 422 and "cuit" in r.get_json()["error"]["details"]["campos"]
    r = admin.post(
        "/api/v1/clientes",
        {"nombre": "Almacén Norte", "cuit": CUIT_VALIDO, "condicion": "cuenta_corriente",
         "limite_credito": "10000.00", "lista_precio_id": X["lista"], "telefono": "11 5555-0000"},
    )  # fmt: skip
    assert r.status_code == 201, r.get_json()
    X["cliente"] = r.get_json()["data"]["id"]
    assert r.get_json()["data"]["cuit"] == "20123456786"
    assert (
        admin.post("/api/v1/clientes", {"nombre": "Otro", "cuit": CUIT_VALIDO}).status_code == 422
    )  # repetido
    X["contado"] = admin.post("/api/v1/clientes", {"nombre": "Kiosco Sur"}).get_json()["data"]["id"]
    assert empleado.post("/api/v1/clientes", {"nombre": "x"}).status_code == 403
    assert empleado.get(f"/api/v1/clientes/{X['cliente']}").status_code == 200


def test_cotizacion_por_escalas_y_permisos(admin, empleado):
    def cotizar(nav, **extra):
        return nav.post(
            "/api/v1/ventas/cotizar",
            {"items": [{"variante_id": X["v"], **extra.pop("item")}], **extra},
            idempotente=False,
        )

    r = cotizar(empleado, item={"cantidad": 5}, cliente_id=X["cliente"])
    linea = r.get_json()["data"]["items"][0]
    assert (linea["precio_unitario"], linea["origen_precio"], linea["subtotal"]) == (
        "90.00",
        "lista",
        "450.00",
    )
    r = cotizar(
        empleado,
        item={"presentacion_id": X["caja"], "cantidad_presentacion": 1},
        cliente_id=X["cliente"],
    )
    assert r.get_json()["data"]["items"][0]["precio_unitario"] == "79.90"  # 24 u. -> escala 24
    r = cotizar(
        empleado,
        item={"presentacion_id": X["caja"], "cantidad_presentacion": 5},
        cliente_id=X["cliente"],
    )
    assert r.get_json()["data"]["subtotal"] == "9060.00"  # 120 x 75,50
    r = cotizar(empleado, item={"cantidad": 5})  # sin cliente: precio base
    assert r.get_json()["data"]["items"][0]["origen_precio"] == "base"
    assert (
        cotizar(empleado, item={"cantidad": 5}, lista_id=X["lista"]).status_code == 403
    )  # lista a mano
    assert cotizar(admin, item={"cantidad": 5}, lista_id=X["lista"]).status_code == 200
    assert _sin_costos(r.get_json())


def test_venta_con_lista_del_cliente_y_total_esperado(empleado):
    cuerpo = {
        "items": [{"variante_id": X["v"], "cantidad": 24}],
        "metodo_pago": "efectivo",
        "cliente_id": X["cliente"],
    }
    r = empleado.post(
        "/api/v1/ventas", {**cuerpo, "total_esperado": "2400.00"}
    )  # precio base: rechazado
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "total_cambio"
    r = empleado.post("/api/v1/ventas", {**cuerpo, "total_esperado": "1917.60"})
    assert r.status_code == 201, r.get_json()
    venta = r.get_json()["data"]
    assert venta["cliente"]["nombre"] == "Almacén Norte" and venta["lista"]["nombre"] == "Mayorista"
    assert venta["items"][0]["precio_unitario"] == "79.90"
    assert _sin_costos(venta)


# ------------------------------------------------------------------ pedidos y reservas
def test_pedido_reservado_limita_el_disponible(empleado, admin, engine_directo):
    stock = _stock(engine_directo, X["v"])  # 204
    movimientos = _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock")
    r = empleado.post(
        "/api/v1/pedidos",
        {"cliente_id": X["cliente"], "reservar": True, "valido_hasta": (date.today() + timedelta(days=7)).isoformat(),
         "items": [{"variante_id": X["v"], "presentacion_id": X["caja"], "cantidad_presentacion": 8}]},
    )  # fmt: skip
    assert r.status_code == 201, r.get_json()
    pedido = r.get_json()["data"]
    X["pedido"] = pedido["id"]
    assert pedido["estado"] == "reservado" and pedido["subtotal"] == "14496.00"  # 192 x 75,50
    assert (
        _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock") == movimientos
    )  # no mueve stock
    assert _stock(engine_directo, X["v"]) == stock

    disponible = stock - 192
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": X["v"], "cantidad": disponible + 1}], "metodo_pago": "efectivo"},
    )
    error = r.get_json()["error"]
    assert r.status_code == 409 and error["details"]["items"][0]["reservado"] == 192
    assert error["details"]["items"][0]["disponible"] == disponible
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": X["v"], "cantidad": disponible}], "metodo_pago": "efectivo"},
    )
    assert r.status_code == 201
    # otro pedido no puede reservar lo ya reservado
    r = empleado.post(
        "/api/v1/pedidos", {"reservar": True, "items": [{"variante_id": X["v"], "cantidad": 1}]}
    )
    assert r.status_code == 409


def test_convertir_pedido_respeta_precios_y_libera_reserva(empleado, admin, engine_directo):
    # Subió el precio de la lista: el presupuesto vigente conserva el cotizado.
    admin.put(
        f"/api/v1/listas-precios/{X['lista']}/escalas",
        {"variante_id": X["v"], "cantidad_minima": 120, "precio": "99.00"},
    )
    r = empleado.post(
        f"/api/v1/pedidos/{X['pedido']}/convertir",
        {"metodo_pago": "transferencia", "total_esperado": "14496.00"},
    )
    assert r.status_code == 200, r.get_json()
    datos = r.get_json()["data"]
    assert datos["pedido"]["estado"] == "convertido" and datos["venta"]["total"] == "14496.00"
    assert datos["venta"]["items"][0]["presentacion"]["cantidad"] == 8
    assert _stock(engine_directo, X["v"]) == 0
    r = empleado.post(
        f"/api/v1/pedidos/{X['pedido']}/convertir",
        {"metodo_pago": "efectivo", "total_esperado": "14496.00"},
    )
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "pedido_cerrado"


def test_pedido_vencido_cancelado_y_sin_stock(app_may, empleado, admin, monkeypatch):
    r = empleado.post("/api/v1/pedidos", {"items": [{"variante_id": X["v"], "cantidad": 10}],
                                          "valido_hasta": date.today().isoformat()})  # fmt: skip
    pedido = r.get_json()["data"]["id"]
    from app.services import pedidos as servicio

    monkeypatch.setattr(servicio, "_hoy_local", lambda session: date.today() + timedelta(days=2))
    r = empleado.post(
        f"/api/v1/pedidos/{pedido}/convertir",
        {"metodo_pago": "efectivo", "total_esperado": "1000.00"},
    )
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "presupuesto_vencido"
    r = empleado.post(
        f"/api/v1/pedidos/{pedido}/convertir",
        {"metodo_pago": "efectivo", "recalcular": True, "total_esperado": "1000.00"},
    )
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "stock_insuficiente"  # stock 0
    assert empleado.post(f"/api/v1/pedidos/{pedido}/reservar", {}).status_code == 409
    r = empleado.post(f"/api/v1/pedidos/{pedido}/cancelar", {"motivo": "El cliente desistió"})
    assert r.status_code == 200 and r.get_json()["data"]["estado"] == "cancelado"
    assert (
        empleado.post(f"/api/v1/pedidos/{pedido}/cancelar", {"motivo": "otra vez"}).status_code
        == 409
    )
    assert empleado.get("/api/v1/pedidos?estado=cancelado").get_json()["meta"]["total"] == 1
    # Un presupuesto abierto que queda así (lo usa el test de inmutabilidad).
    r = empleado.post("/api/v1/pedidos", {"items": [{"variante_id": X["v"], "cantidad": 3}]})
    assert r.status_code == 201 and r.get_json()["data"]["estado"] == "abierto"


# ------------------------------------------------------------------ cuenta corriente
def _comprar(admin, cantidad):
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": X["proveedor"],
            "items": [{"variante_id": X["v"], "cantidad": cantidad, "costo_unitario": "30.00"}],
        },
    )
    assert r.status_code == 201


def test_cuenta_corriente_limite_cobros_y_anulaciones(app_may, admin, empleado):
    _comprar(admin, 500)
    cc = {"metodo_pago": "cuenta_corriente", "cliente_id": X["cliente"]}
    r = empleado.post("/api/v1/ventas", {"items": [{"variante_id": X["v"], "cantidad": 10}], **cc})
    assert r.status_code == 403  # sin ventas.credito
    r = admin.post(
        "/api/v1/ventas",
        {
            "items": [{"variante_id": X["v"], "cantidad": 10}],
            "metodo_pago": "cuenta_corriente",
            "cliente_id": X["contado"],
        },
    )
    assert r.status_code == 422  # cliente de contado
    r = admin.post(
        "/api/v1/ventas", {"items": [{"variante_id": X["v"], "cantidad": 60}], **cc}
    )  # 60 x 79,90
    assert r.status_code == 201, r.get_json()
    v1 = r.get_json()["data"]
    assert v1["saldo_pendiente"] == "4794.00"
    r = admin.post(
        "/api/v1/ventas", {"items": [{"variante_id": X["v"], "cantidad": 70}], **cc}
    )  # 5593 > disponible
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "limite_credito_excedido"
    r = admin.post("/api/v1/ventas", {"items": [{"variante_id": X["v"], "cantidad": 20}], **cc})
    v2 = r.get_json()["data"]  # 20 u. < 24: escala desde 1 -> 20 x 90,00 = 1800,00

    caja = _entrar(app_may, "caja@example.com", PWD_CAJA)
    r = caja.post(
        "/api/v1/cobros",
        {"cliente_id": X["cliente"], "importe": "5000.00", "metodo_pago": "efectivo"},
    )
    assert r.status_code == 201, r.get_json()
    cobro = r.get_json()["data"]
    assert [(i["venta_id"], i["importe"]) for i in cobro["imputaciones"]] == [
        (v1["id"], "4794.00"),
        (v2["id"], "206.00"),
    ]
    cuenta = caja.get(f"/api/v1/clientes/{X['cliente']}/cuenta").get_json()["data"]
    assert cuenta["saldo"] == "1594.00" and [p["pendiente"] for p in cuenta["pendientes"]] == [
        "1594.00"
    ]
    assert cuenta["movimientos"][-1]["saldo"] == "1594.00"
    assert _sin_costos(cuenta)

    r = caja.post("/api/v1/cobros", {"cliente_id": X["cliente"], "importe": "100.00", "metodo_pago": "transferencia",
                                     "imputaciones": [{"venta_id": v2["id"], "importe": "2000.00"}]})  # fmt: skip
    assert r.status_code == 422  # más que el pendiente

    r = admin.post(f"/api/v1/ventas/{v1['id']}/anular", {"motivo": "Error de carga"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "venta_con_cobros"
    assert (
        caja.post(
            f"/api/v1/cobros/{cobro['id']}/anular", {"motivo": "Cheque rechazado"}
        ).status_code
        == 403
    )
    r = admin.post(f"/api/v1/cobros/{cobro['id']}/anular", {"motivo": "Cheque rechazado"})
    assert r.status_code == 200 and r.get_json()["data"]["estado"] == "anulado"
    assert (
        caja.get(f"/api/v1/clientes/{X['cliente']}/cuenta").get_json()["data"]["saldo"] == "6594.00"
    )
    r = admin.post(f"/api/v1/ventas/{v1['id']}/anular", {"motivo": "Error de carga"})
    assert r.status_code == 200
    assert caja.get(f"/api/v1/clientes/{X['cliente']}").get_json()["data"]["saldo"] == "1800.00"


# ------------------------------------------------------------------ inmutabilidad y conciliación
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE detalle_pedidos SET cantidad = cantidad + 1",
        "DELETE FROM detalle_pedidos",
        "UPDATE imputaciones SET importe = importe + 1",
        "DELETE FROM cobros",
        "UPDATE pedidos SET subtotal = subtotal + 1 WHERE estado = 'abierto'",
        "UPDATE pedidos SET estado = 'abierto' WHERE estado = 'convertido'",
        "UPDATE cobros SET importe = 1 WHERE estado = 'anulado'",
        "UPDATE ventas SET cliente_id = NULL WHERE cliente_id IS NOT NULL",
        "DELETE FROM pedidos",
    ],
)
def test_la_base_protege_el_historial(engine_directo, sql):
    with engine_directo.connect() as c:
        hay = c.execute(
            text(
                "SELECT (SELECT COUNT(*) FROM detalle_pedidos) + (SELECT COUNT(*) FROM imputaciones)"
            )
        ).scalar()
        assert hay > 0
        with pytest.raises(DBAPIError):
            c.execute(text(sql))
            c.commit()
        c.rollback()


def test_checks_de_coherencia(engine_directo):
    with engine_directo.connect() as c, pytest.raises(DBAPIError):
        c.execute(text(
            "INSERT INTO ventas (numero, usuario_id, fecha, subtotal, total, metodo_pago, clave_idempotencia, hash_payload)"
            " VALUES (999, 1, NOW(6), 0, 0, 'cuenta_corriente', UUID(), REPEAT('a', 64))"
        ))  # fmt: skip


def test_conciliacion_final(engine_directo):
    with engine_directo.connect() as c:
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}


def test_buscador_encuentra_el_codigo_de_un_bulto(empleado):
    r = empleado.get("/api/v1/variantes?q=17790000000014")
    datos = r.get_json()["data"]
    assert [v["id"] for v in datos] == [X["v"]]
    assert datos[0]["presentacion_escaneada"] == {
        "id": X["caja"],
        "nombre": "Caja x24",
        "factor": 24,
    }
    normal = empleado.get("/api/v1/variantes?q=GAS-500").get_json()["data"][0]
    assert normal["presentacion_escaneada"] is None

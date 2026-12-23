"""Reintentos simultáneos con la misma clave, con hilos y bloqueos reales de MySQL.

Cada caso retiene el primer bloqueo de la operación desde otra conexión. Así las dos
solicitudes pasan la búsqueda de la clave antes de que ninguna haya confirmado: es la
carrera real entre un reintento y la solicitud original que todavía está en curso.
"""

from __future__ import annotations

import threading
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, esperar_bloqueo, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD = "frase segura del responsable 2026"
X: dict = {}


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
    return preparar_cuentas(url_base_temporal, password_admin=PWD, password_empleado=PWD + " b")


@pytest.fixture
def app_r(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def navs(app_r):
    pareja = [Navegador(app_r) for _ in range(2)]
    for nav in pareja:
        assert nav.login("admin@example.com", PWD).status_code == 200
    return pareja


def _uno(engine, sql, **p):
    with engine.connect() as c:
        return c.execute(text(sql), p).scalar()


def _stock(engine):
    return _uno(engine, "SELECT stock_actual FROM variantes WHERE id = :v", v=X["v"])


def _fijar_stock(nav, cantidad):
    r = nav.post(
        "/api/v1/movimientos/conteo",
        {"variante_id": X["v"], "cantidad_contada": cantidad, "motivo": "Preparación"},
    )
    assert r.status_code in (200, 201), r.get_json()


def _a_la_vez(engine, bloqueo, navs, url, cuerpos, clave):
    """Envía las dos solicitudes con el primer bloqueo retenido y después lo libera."""
    respuestas = [None, None]

    def enviar(i):
        respuestas[i] = navs[i].post(url, cuerpos[i], clave=clave)

    hilos = [threading.Thread(target=enviar, args=(i,)) for i in range(2)]
    with engine.connect() as c:
        tx = c.begin()
        assert c.execute(text(bloqueo + " FOR UPDATE")).first() is not None
        for h in hilos:
            h.start()
        esperar_bloqueo(c, 2)
        assert all(h.is_alive() for h in hilos), "las solicitudes no llegaron a solaparse"
        tx.rollback()
    for h in hilos:
        h.join(timeout=60)
    return respuestas


def _una_sola(respuestas, estado):
    assert [r.status_code for r in respuestas] == [estado] * 2, [r.get_json() for r in respuestas]
    assert respuestas[0].get_json() == respuestas[1].get_json()
    assert sum(1 for r in respuestas if r.headers.get("Idempotent-Replayed")) == 1


def _variante():
    return f"SELECT id FROM variantes WHERE id = {X['v']}"


def test_preparacion(navs):
    nav = navs[0]
    r = nav.post(
        "/api/v1/productos",
        {
            "nombre": "Artículo de reintentos",
            "variantes": [
                {"sku": "REI-1", "precio_compra": "5", "precio_venta": "10", "stock_inicial": 100}
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    X["v"] = r.get_json()["data"]["variantes"][0]["id"]
    X["prov"] = nav.post("/api/v1/proveedores", {"nombre_comercial": "Proveedor R"}).get_json()[
        "data"
    ]["id"]
    X["cli"] = nav.post(
        "/api/v1/clientes", {"nombre": "Cliente R", "condicion": "cuenta_corriente"}
    ).get_json()["data"]["id"]


# ------------------------------------------------------------------ ventas
@pytest.mark.parametrize(
    ("stock", "queda"),
    [(20, 15), (7, 2), (5, 0)],
    ids=["sobrante", "alcanza_para_una", "exacto"],
)
def test_venta_simultanea_se_registra_una_vez(navs, engine_directo, stock, queda):
    _fijar_stock(navs[0], stock)
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    cuerpo = {
        "items": [{"variante_id": X["v"], "cantidad": 5}],
        "metodo_pago": "efectivo",
        "total_esperado": "50.00",
    }
    respuestas = _a_la_vez(
        engine_directo,
        _variante(),
        navs,
        "/api/v1/ventas",
        [cuerpo, cuerpo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 201)
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes + 1
    assert _stock(engine_directo) == queda


def test_venta_simultanea_sin_stock_no_registra_ninguna(navs, engine_directo):
    _fijar_stock(navs[0], 4)
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    cuerpo = {"items": [{"variante_id": X["v"], "cantidad": 5}], "metodo_pago": "efectivo"}
    clave = str(uuid.uuid4())
    respuestas = _a_la_vez(
        engine_directo, _variante(), navs, "/api/v1/ventas", [cuerpo, cuerpo], clave
    )
    assert [r.status_code for r in respuestas] == [409, 409]
    assert {r.get_json()["error"]["code"] for r in respuestas} == {"stock_insuficiente"}
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes
    assert _stock(engine_directo) == 4
    # La clave no quedó consumida: el mismo intento, corregido, se registra.
    cuerpo["items"][0]["cantidad"] = 4
    assert navs[0].post("/api/v1/ventas", cuerpo, clave=clave).status_code == 201


def test_carrito_editado_durante_la_solicitud_original(navs, engine_directo):
    """Misma clave y otros datos a la vez: se registra una y la otra recibe cuál fue."""
    _fijar_stock(navs[0], 50)
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    cuerpos = [
        {"items": [{"variante_id": X["v"], "cantidad": n}], "metodo_pago": "efectivo"}
        for n in (2, 3)
    ]
    respuestas = _a_la_vez(
        engine_directo, _variante(), navs, "/api/v1/ventas", cuerpos, str(uuid.uuid4())
    )
    assert sorted(r.status_code for r in respuestas) == [201, 409]
    ganadora = next(r for r in respuestas if r.status_code == 201).get_json()["data"]
    error = next(r for r in respuestas if r.status_code == 409).get_json()["error"]
    assert error["code"] == "clave_idempotencia_reutilizada"
    assert error["details"]["registrada"]["id"] == ganadora["id"]
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes + 1


# ------------------------------------------------------------------ compras y pedidos
def test_compra_simultanea(navs, engine_directo):
    stock = _stock(engine_directo)
    cuerpo = {
        "proveedor_id": X["prov"],
        "nro_comprobante": "A-0001",
        "items": [{"variante_id": X["v"], "cantidad": 10, "costo_unitario": "5.00"}],
    }
    respuestas = _a_la_vez(
        engine_directo,
        _variante(),
        navs,
        "/api/v1/compras",
        [cuerpo, cuerpo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 201)
    assert _stock(engine_directo) == stock + 10
    X["compra"] = respuestas[0].get_json()["data"]["id"]


def test_pedido_con_reserva_exacta(navs, engine_directo):
    _fijar_stock(navs[0], 6)
    cuerpo = {
        "items": [{"variante_id": X["v"], "cantidad": 6}],
        "reservar": True,
        "cliente_id": X["cli"],
    }
    respuestas = _a_la_vez(
        engine_directo,
        _variante(),
        navs,
        "/api/v1/pedidos",
        [cuerpo, cuerpo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 201)
    X["pedido"] = respuestas[0].get_json()["data"]["id"]
    assert _uno(engine_directo, "SELECT COUNT(*) FROM pedidos") == 1


def test_conversion_simultanea(navs, engine_directo):
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    cuerpo = {"metodo_pago": "cuenta_corriente", "total_esperado": "60.00"}
    respuestas = _a_la_vez(
        engine_directo,
        f"SELECT id FROM pedidos WHERE id = {X['pedido']}",
        navs,
        f"/api/v1/pedidos/{X['pedido']}/convertir",
        [cuerpo, cuerpo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 200)
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes + 1
    assert _stock(engine_directo) == 0
    X["venta"] = respuestas[0].get_json()["data"]["venta"]["id"]


# ------------------------------------------------------------------ cobros y anulaciones
def test_cobro_y_anulacion_simultaneos(navs, engine_directo):
    cuerpo = {
        "cliente_id": X["cli"],
        "importe": "60.00",
        "metodo_pago": "efectivo",
        "imputaciones": [{"venta_id": X["venta"], "importe": "60.00"}],
    }
    respuestas = _a_la_vez(
        engine_directo,
        f"SELECT id FROM clientes WHERE id = {X['cli']}",
        navs,
        "/api/v1/cobros",
        [cuerpo, cuerpo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 201)
    assert _uno(engine_directo, "SELECT COUNT(*) FROM cobros") == 1
    cobro = respuestas[0].get_json()["data"]["id"]
    motivo = {"motivo": "Prueba de anulación"}
    respuestas = _a_la_vez(
        engine_directo,
        f"SELECT id FROM cobros WHERE id = {cobro}",
        navs,
        f"/api/v1/cobros/{cobro}/anular",
        [motivo, motivo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 200)


@pytest.mark.parametrize("entidad", ["venta", "compra"])
def test_anulacion_simultanea(navs, engine_directo, entidad):
    if entidad == "compra":
        _fijar_stock(navs[0], 10)
    stock = _stock(engine_directo)
    tabla, id_ = f"{entidad}s", X[entidad]
    motivo = {"motivo": "Prueba de anulación"}
    respuestas = _a_la_vez(
        engine_directo,
        f"SELECT id FROM {tabla} WHERE id = {id_}",
        navs,
        f"/api/v1/{tabla}/{id_}/anular",
        [motivo, motivo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 200)
    assert _stock(engine_directo) == stock + (6 if entidad == "venta" else -10)
    # Con otra clave es otra intención: el error de negocio se conserva.
    r = navs[0].post(f"/api/v1/{tabla}/{id_}/anular", motivo)
    assert r.status_code == 409 and r.get_json()["error"]["code"] == f"{entidad}_ya_anulada"


def test_cancelacion_simultanea_de_pedido(navs, engine_directo):
    r = navs[0].post("/api/v1/pedidos", {"items": [{"variante_id": X["v"], "cantidad": 1}]})
    pedido = r.get_json()["data"]["id"]
    motivo = {"motivo": "Prueba de cancelación"}
    respuestas = _a_la_vez(
        engine_directo,
        f"SELECT id FROM pedidos WHERE id = {pedido}",
        navs,
        f"/api/v1/pedidos/{pedido}/cancelar",
        [motivo, motivo],
        str(uuid.uuid4()),
    )
    _una_sola(respuestas, 200)


# ------------------------------------------------------------------ pérdida de conexión
@pytest.mark.parametrize("confirmo", [True, False], ids=["confirmo", "no_confirmo"])
def test_conexion_perdida_al_confirmar(app_r, navs, engine_directo, monkeypatch, confirmo):
    """MySQL corta durante el COMMIT: se consulta la clave en vez de informar un error."""
    _fijar_stock(navs[0], 9)
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    with app_r.app_context():
        clase = type(db.session())
    original = clase.commit
    cortes = []

    def commit(self):
        if cortes:
            return original(self)
        cortes.append(1)
        if confirmo:
            original(self)
        raise OperationalError("COMMIT", None, Exception(2013, "Lost connection (simulada)"))

    cuerpo = {"items": [{"variante_id": X["v"], "cantidad": 2}], "metodo_pago": "efectivo"}
    clave = str(uuid.uuid4())
    monkeypatch.setattr(clase, "commit", commit)
    r = navs[0].post("/api/v1/ventas", cuerpo, clave=clave)
    monkeypatch.undo()
    assert cortes
    if confirmo:
        assert r.status_code == 201, r.get_json()
        assert r.headers["Idempotent-Replayed"] == "true"
    else:
        assert r.status_code == 503, r.get_json()
        assert r.get_json()["error"]["code"] == "conexion_interrumpida"
        assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes
        assert navs[0].post("/api/v1/ventas", cuerpo, clave=clave).status_code == 201
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == antes + 1
    assert _stock(engine_directo) == 7


def test_conciliacion_final(engine_directo):
    with engine_directo.connect() as c:
        assert not any(conciliacion.verificar(c).values())

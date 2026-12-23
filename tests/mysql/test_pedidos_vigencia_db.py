"""Vigencia de los pedidos: qué precio y qué lista se cobran al convertir un pedido, y qué pasa
con lo ya reservado cuando se desactiva el producto."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app
from tests.mysql.test_reintentos_db import PWD, _uno, cuentas, engine_directo  # noqa: F401

pytestmark = pytest.mark.mysql


@pytest.fixture
def app_p(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):  # noqa: F811
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def nav(app_p):
    n = Navegador(app_p)
    assert n.login("admin@example.com", PWD).status_code == 200
    return n


def _ok(r, estado=(200, 201)):
    assert r.status_code in estado, r.get_json()
    return r.get_json()["data"]


def _error(r, estado, codigo):
    assert r.status_code == estado, r.get_json()
    assert r.get_json()["error"]["code"] == codigo, r.get_json()
    return r.get_json()["error"]


_n = iter(range(1, 1000))


def _producto(nav, precio="100.00", stock=50):
    n = next(_n)
    p = _ok(
        nav.post(
            "/api/v1/productos",
            {
                "nombre": f"Artículo {n}",
                "variantes": [
                    {
                        "sku": f"VIG-{n}",
                        "precio_compra": "1",
                        "precio_venta": precio,
                        "stock_inicial": stock,
                    }
                ],
            },
        )
    )
    return p["id"], p["variantes"][0]["id"]


def _lista(nav, variante, precio):
    lista = _ok(nav.post("/api/v1/listas-precios", {"nombre": f"Lista {next(_n)}"}))["id"]
    _escala(nav, lista, variante, precio)
    return lista


def _escala(nav, lista, variante, precio):
    _ok(
        nav.put(
            f"/api/v1/listas-precios/{lista}/escalas",
            {"variante_id": variante, "cantidad_minima": 1, "precio": precio},
        )
    )


def _cliente(nav, **extra):
    return _ok(nav.post("/api/v1/clientes", {"nombre": f"Cliente {next(_n)}", **extra}))["id"]


def _pedido(nav, variante, cantidad=2, **extra):
    return _ok(
        nav.post(
            "/api/v1/pedidos",
            {"items": [{"variante_id": variante, "cantidad": cantidad}], **extra},
        )
    )["id"]


def _convertir(nav, pedido, total, **extra):
    cuerpo = {"metodo_pago": "efectivo", **extra}
    if total is not None:
        cuerpo["total_esperado"] = total
    return nav.post(f"/api/v1/pedidos/{pedido}/convertir", cuerpo)


def _intacto(engine, pedido, ventas, estado="abierto"):
    assert _uno(engine, "SELECT estado FROM pedidos WHERE id = :p", p=pedido) == estado
    assert _uno(engine, "SELECT COUNT(*) FROM ventas") == ventas


# ------------------------------------------------------------------
def test_convertir_exige_el_total_que_se_acepto(nav, engine_directo):  # noqa: F811
    _, v = _producto(nav)
    lista = _lista(nav, v, "80.00")
    pedido = _pedido(nav, v, lista_id=lista)  # 160,00
    ventas = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    _escala(nav, lista, v, "95.00")

    error = _error(_convertir(nav, pedido, None), 422, "validacion")
    assert "total_esperado" in error["details"]["campos"]

    hoy = _ok(nav.get(f"/api/v1/pedidos/{pedido}/cotizacion"))
    assert (hoy["subtotal"], hoy["subtotal_presupuesto"]) == ("190.00", "160.00")
    assert hoy["vencido"] is False and hoy["lista"]["id"] == lista

    # Recalcula, pero acepta el importe viejo: no se registra nada.
    _error(_convertir(nav, pedido, "160.00", recalcular=True), 409, "total_cambio")
    # Y al revés: cree que paga el nuevo pero no pidió recalcular.
    _error(_convertir(nav, pedido, "190.00"), 409, "total_cambio")
    _intacto(engine_directo, pedido, ventas)

    # Volvió a cambiar entre que miró el importe y confirmó.
    _escala(nav, lista, v, "97.00")
    _error(_convertir(nav, pedido, "190.00", recalcular=True), 409, "total_cambio")
    _intacto(engine_directo, pedido, ventas)

    venta = _ok(_convertir(nav, pedido, "194.00", recalcular=True))["venta"]
    assert venta["total"] == "194.00"
    _error(nav.get(f"/api/v1/pedidos/{pedido}/cotizacion"), 409, "pedido_cerrado")


def test_presupuesto_vencido_se_cotiza_y_se_acepta(nav, monkeypatch):
    _, v = _producto(nav)
    pedido = _pedido(nav, v, valido_hasta=date.today().isoformat())
    from app.services import pedidos

    monkeypatch.setattr(pedidos, "_hoy_local", lambda session: date.today() + timedelta(days=2))
    _error(_convertir(nav, pedido, "200.00"), 409, "presupuesto_vencido")
    assert _ok(nav.get(f"/api/v1/pedidos/{pedido}/cotizacion"))["vencido"] is True
    assert _ok(_convertir(nav, pedido, "200.00", recalcular=True))["venta"]["total"] == "200.00"


def test_crear_pedido_con_cotizacion_vieja(nav, engine_directo):  # noqa: F811
    _, v = _producto(nav)
    antes = _uno(engine_directo, "SELECT COUNT(*) FROM pedidos")
    cuerpo = {"items": [{"variante_id": v, "cantidad": 3}], "total_esperado": "270.00"}
    _error(nav.post("/api/v1/pedidos", cuerpo), 409, "total_cambio")
    assert _uno(engine_directo, "SELECT COUNT(*) FROM pedidos") == antes
    assert _ok(nav.post("/api/v1/pedidos", {**cuerpo, "total_esperado": "300.00"}))["id"]


# ------------------------------------------------------------------
@pytest.mark.parametrize("cliente_con_lista", [True, False])
def test_recalcular_no_usa_una_lista_desactivada(nav, engine_directo, cliente_con_lista):  # noqa: F811
    _, v = _producto(nav)
    vieja = _lista(nav, v, "60.00")
    propia = _lista(nav, v, "85.00") if cliente_con_lista else None
    cliente = _cliente(nav, **({"lista_precio_id": propia} if propia else {}))
    pedido = _pedido(nav, v, cliente_id=cliente, lista_id=vieja)
    otro = _pedido(nav, v, cliente_id=cliente, lista_id=vieja)
    _ok(nav.patch(f"/api/v1/listas-precios/{vieja}", {"activo": False}))

    total = "170.00" if cliente_con_lista else "200.00"
    hoy = _ok(nav.get(f"/api/v1/pedidos/{pedido}/cotizacion"))
    assert hoy["subtotal"] == total and (hoy["lista"] or {}).get("id") == propia
    venta = _ok(_convertir(nav, pedido, total, recalcular=True))["venta"]
    assert venta["total"] == total and (venta["lista"] or {}).get("id") == propia
    # Sin recalcular se respeta lo presupuestado, con la lista con la que se cotizó.
    venta = _ok(_convertir(nav, otro, "120.00"))["venta"]
    assert venta["total"] == "120.00" and venta["lista"]["id"] == vieja


# ------------------------------------------------------------------
@pytest.mark.parametrize("que", ["producto", "variante", "presentacion"])
def test_pedido_reservado_se_entrega_aunque_se_desactive(nav, engine_directo, que):  # noqa: F811
    producto, v = _producto(nav, stock=12)
    pack = _ok(nav.post(f"/api/v1/variantes/{v}/presentaciones", {"nombre": "x6", "factor": 6}))
    items = [{"variante_id": v, "presentacion_id": pack["id"], "cantidad_presentacion": 1}]
    reservado = _ok(nav.post("/api/v1/pedidos", {"items": items, "reservar": True}))["id"]
    abierto = _ok(nav.post("/api/v1/pedidos", {"items": items}))["id"]
    url = {
        "producto": f"/api/v1/productos/{producto}",
        "variante": f"/api/v1/variantes/{v}",
        "presentacion": f"/api/v1/presentaciones/{pack['id']}",
    }[que]
    _ok(nav.patch(url, {"activo": False}))

    # Lo que no estaba comprometido sigue bloqueado: ni pedido nuevo, ni reserva, ni conversión.
    assert nav.post("/api/v1/pedidos", {"items": items}).status_code in (409, 422)
    r = _convertir(nav, abierto, "600.00")
    assert r.status_code in (409, 422)
    # El mensaje dice cuál es el producto.
    assert "VIG-" in r.get_json()["error"]["message"]

    assert _ok(nav.get(f"/api/v1/pedidos/{reservado}/cotizacion"))["subtotal"] == "600.00"
    assert _ok(_convertir(nav, reservado, "600.00"))["venta"]["total"] == "600.00"
    assert _uno(engine_directo, "SELECT stock_actual FROM variantes WHERE id = :v", v=v) == 6
    assert (
        _uno(engine_directo, "SELECT COUNT(*) FROM pedidos WHERE estado = 'reservado'") == 0
    )  # no queda stock retenido


# ------------------------------------------------------------------
def test_convertir_sin_lista_no_adopta_la_que_el_cliente_recibio_despues(nav):
    _, v = _producto(nav)
    cliente = _cliente(nav)
    pedido = _pedido(nav, v, cliente_id=cliente)
    lista = _lista(nav, v, "70.00")
    _ok(nav.patch(f"/api/v1/clientes/{cliente}", {"lista_precio_id": lista}))
    venta = _ok(_convertir(nav, pedido, "200.00"))["venta"]
    assert venta["total"] == "200.00" and venta["lista"] is None


def test_conciliacion_final(engine_directo):  # noqa: F811
    with engine_directo.connect() as c:
        assert not any(conciliacion.verificar(c).values())

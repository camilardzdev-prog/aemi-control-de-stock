"""Límites y políticas contra MySQL: importes fuera de rango, políticas comerciales,
orden de bloqueos, deuda de clientes, reservas comprometidas y consultas por página."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

import pytest
from sqlalchemy import bindparam, event, text

from app.extensions import db
from app.services import conciliacion
from app.services import cuentas as servicio_cuentas
from tests.mysql.ayudantes import Navegador, crear_app, esperar_bloqueo
from tests.mysql.test_pedidos_vigencia_db import (
    _cliente,
    _convertir,
    _error,
    _lista,
    _ok,
    _pedido,
    _producto,
)
from tests.mysql.test_reintentos_db import PWD, _uno, cuentas, engine_directo  # noqa: F401

pytestmark = pytest.mark.mysql
POLITICAS = "/api/v1/configuracion/politicas"


@pytest.fixture
def app_o(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):  # noqa: F811
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


def _entrar(app, email="admin@example.com", pwd=PWD):
    n = Navegador(app)
    assert n.login(email, pwd).status_code == 200
    return n


@pytest.fixture
def nav(app_o):
    return _entrar(app_o)


@pytest.fixture
def empleado(app_o):
    return _entrar(app_o, "empleado@example.com", PWD + " b")


def _venta(nav, variante, cantidad=1, **extra):
    return nav.post(
        "/api/v1/ventas",
        {
            "items": [{"variante_id": variante, "cantidad": cantidad}],
            "metodo_pago": "efectivo",
            **extra,
        },
    )


# ------------------------------------------------------------------
@pytest.mark.parametrize("valor", [10**30, "1" + "0" * 40, -(10**30), 1e300, "9" * 200])
def test_importe_enorme_es_422_y_no_500(nav, valor):
    _, v = _producto(nav)
    cliente = _cliente(nav, condicion="cuenta_corriente")
    r = _venta(nav, v, descuento=valor)
    assert "descuento" in _error(r, 422, "validacion")["details"]["campos"]
    r = nav.post(
        "/api/v1/cobros", {"cliente_id": cliente, "importe": valor, "metodo_pago": "efectivo"}
    )
    assert "importe" in _error(r, 422, "validacion")["details"]["campos"]


@pytest.mark.parametrize("campo", ["variante_id", "cantidad"])
def test_entero_enorme_no_es_500(nav, campo):
    _, v = _producto(nav)
    item = {"variante_id": v, "cantidad": 1, campo: 10**30}
    r = nav.post("/api/v1/ventas", {"items": [item], "metodo_pago": "efectivo"})
    assert r.status_code == 422, r.get_json()


@pytest.mark.parametrize("fecha", ["9999-12-31", "0001-01-01"])
def test_fecha_extrema_es_422_y_no_500(nav, fecha):
    for ruta in ("ventas", "compras", "pedidos", "cobros", "movimientos", "auditoria",
                 "informes/ventas", "informes/movimientos", "informes/mas-vendidos",
                 "analisis/ventas", "analisis/participacion"):  # fmt: skip
        _error(nav.get(f"/api/v1/{ruta}?desde={fecha}&hasta={fecha}"), 422, "validacion")
    _error(nav.get(f"/api/v1/resumen-diario/vista-previa?fecha={fecha}"), 422, "validacion")


@pytest.mark.parametrize("valor", ["²", "1.5", "abc"])
def test_entero_invalido_en_la_url_es_422(nav, valor):
    for ruta in (
        "pedidos?cliente_id",
        "cobros?cliente_id",
        "ventas?semanas",
        "movimientos?usuario_id",
    ):
        _error(nav.get(f"/api/v1/{ruta}={valor}"), 422, "validacion")


# ------------------------------------------------------------------ tope de descuento
def test_tope_de_descuento_configurable(nav, empleado, engine_directo):  # noqa: F811
    _, v = _producto(nav)  # 100,00
    assert _ok(nav.get(POLITICAS)) == {
        "descuento_maximo_porcentaje": None,
        "liberar_reservas_vencidas": False,
    }
    # Sin un máximo definido, solo descuenta el administrador: ni en una venta ni al convertir.
    ventas = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    pedido = _pedido(nav, v)
    for r in (
        _venta(empleado, v, descuento="0.01"),
        _convertir(empleado, pedido, "199.99", descuento="0.01"),
    ):
        campo = _error(r, 422, "descuento_sin_definir")["details"]["campos"]["descuento"][0]
        assert "administrador" in campo and "Configuración" in campo
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == ventas
    assert _ok(_venta(empleado, v, descuento="0"))["total"] == "100.00"
    assert _ok(_convertir(empleado, pedido, "200.00"))["venta"]["total"] == "200.00"
    assert _ok(_venta(nav, v, descuento="100.00"))["total"] == "0.00"

    assert empleado.put(POLITICAS, {}).status_code == 403
    malo = {"descuento_maximo_porcentaje": "100.01", "liberar_reservas_vencidas": False}
    _error(nav.put(POLITICAS, malo), 422, "validacion")
    _ok(nav.put(POLITICAS, {**malo, "descuento_maximo_porcentaje": "12.5"}))

    ventas = _uno(engine_directo, "SELECT COUNT(*) FROM ventas")
    error = _error(_venta(empleado, v, descuento="12.51"), 422, "descuento_excedido")
    assert "12,5 %" in error["details"]["campos"]["descuento"][0]
    assert _uno(engine_directo, "SELECT COUNT(*) FROM ventas") == ventas
    assert _ok(_venta(empleado, v, descuento="12.50"))["total"] == "87.50"
    assert _ok(_venta(nav, v, descuento="90.00"))["total"] == "10.00"  # administrador: sin tope

    # Convertir un pedido no es una forma de saltearlo.
    pedido = _pedido(nav, v)
    _error(_convertir(empleado, pedido, "100.00", descuento="100.00"), 422, "descuento_excedido")
    assert _ok(_convertir(empleado, pedido, "180.00", descuento="20.00"))["venta"]["total"]

    _ok(nav.put(POLITICAS, {**malo, "descuento_maximo_porcentaje": None}))
    accion = "SELECT COUNT(*) FROM auditoria WHERE accion = 'politicas.configurar'"
    assert _uno(engine_directo, accion) == 2


# ------------------------------------------------------------------ reservas vencidas
def test_un_precio_de_lista_no_es_un_descuento(nav, empleado):
    _, v = _producto(nav)  # 100,00
    cliente = _cliente(nav, lista_precio_id=_lista(nav, v, "60.00"))
    venta = _ok(_venta(empleado, v, cliente_id=cliente))
    assert (venta["total"], venta["descuento"]) == ("60.00", "0.00")
    pedido = _pedido(empleado, v, cliente_id=cliente)
    assert _ok(_convertir(empleado, pedido, "120.00"))["venta"]["total"] == "120.00"
    # Sobre ese precio tampoco puede descontar, y no hay otra forma de bajarlo.
    r = _venta(empleado, v, cliente_id=cliente, descuento="1")
    _error(r, 422, "descuento_sin_definir")
    item = {"variante_id": v, "cantidad": 1}
    for extra in ({"precio_unitario": "1.00"}, {"descuento": "1.00"}):
        cuerpo = {"items": [{**item, **extra}], "metodo_pago": "efectivo"}
        _error(empleado.post("/api/v1/ventas", cuerpo), 422, "validacion")
    otra = _lista(nav, v, "1.00")
    assert _venta(empleado, v, lista_id=otra).status_code == 403


def test_liberar_reservas_vencidas(app_o, nav, monkeypatch):
    from app.services import informes

    _, v = _producto(nav, stock=10)
    real = informes.hoy_local
    with app_o.app_context():
        from app.services import stock

        hoy = real(stock.zona_horaria_negocio(db.session))
    vencido = _pedido(nav, v, 6, reservar=True, valido_hasta=hoy.isoformat())
    vigente = _pedido(nav, v, 3, reservar=True, valido_hasta=(hoy + timedelta(days=9)).isoformat())
    sin_fecha = _pedido(nav, v, 1, reservar=True)
    monkeypatch.setattr(informes, "hoy_local", lambda zona: real(zona) + timedelta(days=1))

    def estados():
        return [
            _ok(nav.get(f"/api/v1/pedidos/{p}"))["estado"] for p in (vencido, vigente, sin_fecha)
        ]

    correr = app_o.test_cli_runner().invoke
    assert "desactivado" in correr(args=["stock", "liberar-reservas"]).output
    assert estados() == ["reservado"] * 3 and _venta(nav, v).status_code == 409
    fila = next(p for p in _ok(nav.get("/api/v1/pedidos")) if p["id"] == vencido)
    assert fila["vencido"] is True

    _ok(
        nav.put(POLITICAS, {"descuento_maximo_porcentaje": None, "liberar_reservas_vencidas": True})
    )
    r = correr(args=["stock", "liberar-reservas"])
    assert r.exit_code == 0 and "Reservas liberadas: P-" in r.output, r.output
    assert estados() == ["abierto", "reservado", "reservado"]
    assert _venta(nav, v, 6).status_code == 201
    assert "No hay" in correr(args=["stock", "liberar-reservas"]).output
    _ok(
        nav.put(
            POLITICAS, {"descuento_maximo_porcentaje": None, "liberar_reservas_vencidas": False}
        )
    )


# ------------------------------------------------------------------ ajustes bajo lo reservado
def test_ajuste_por_debajo_de_lo_reservado_lo_advierte(nav):
    _, v = _producto(nav, stock=10)
    _pedido(nav, v, 8, reservar=True)
    cuerpo = {"tipo": "perdida", "motivo": "Rotura", "items": [{"variante_id": v, "cantidad": 2}]}
    assert _ok(nav.post("/api/v1/movimientos", cuerpo))["reservas_comprometidas"] == []
    [aviso] = _ok(nav.post("/api/v1/movimientos", cuerpo))["reservas_comprometidas"]
    assert (aviso["variante_id"], aviso["stock"], aviso["reservado"]) == (v, 6, 8)
    conteo = {"variante_id": v, "cantidad_contada": 5, "motivo": "Conteo"}
    datos = _ok(nav.post("/api/v1/movimientos/conteo", conteo))
    assert datos["reservas_comprometidas"][0]["stock"] == 5


# ------------------------------------------------------------------ bloqueos
def test_venta_cobro_y_anulacion_a_la_vez_sin_deadlock(
    app_o,
    engine_directo,  # noqa: F811
    caplog,
    request,
    monkeypatch,
):
    """Antes: venta (variantes) → cobro (cliente) → anulación (venta) → venta, un ciclo."""
    from app.services import clientes

    navs = [_entrar(app_o) for _ in range(3)]
    _, v = _producto(navs[0])
    cliente = _cliente(navs[0], condicion="cuenta_corriente")
    cc = {"metodo_pago": "cuenta_corriente", "cliente_id": cliente}
    vieja = _ok(_venta(navs[0], v, **cc))["id"]
    cobro = {"cliente_id": cliente, "importe": "30.00", "metodo_pago": "efectivo"}
    acciones = {
        "venta": lambda: _venta(navs[0], v, **cc),
        "anulacion": lambda: navs[1].post(f"/api/v1/ventas/{vieja}/anular", {"motivo": "Prueba"}),
        "cobro": lambda: navs[2].post("/api/v1/cobros", cobro),
    }
    respuestas = {}
    hilos = [
        threading.Thread(target=lambda n=n, f=f: respuestas.update({n: f()}), name=n)
        for n, f in acciones.items()
    ]
    bloquear = clientes.bloquear
    con_variantes, seguir = threading.Event(), threading.Event()

    def bloquear_despacio(session, cliente_id):
        # La venta ya tiene las variantes: espera a que las otras dos tomen lo suyo.
        if threading.current_thread().name == "venta":
            con_variantes.set()
            seguir.wait(30)
        return bloquear(session, cliente_id)

    monkeypatch.setattr(clientes, "bloquear", bloquear_despacio)
    # El logger de la app no propaga al raíz: hay que escucharlo directamente.
    registro = logging.getLogger("app.services.transacciones")
    registro.addHandler(caplog.handler)
    request.addfinalizer(lambda: registro.removeHandler(caplog.handler))
    with caplog.at_level(logging.WARNING, logger=registro.name):
        h_venta, h_anulacion, h_cobro = hilos
        try:
            h_venta.start()
            assert con_variantes.wait(20)
            with engine_directo.connect() as c:
                h_anulacion.start()
                esperar_bloqueo(c)  # espera las variantes
                h_cobro.start()
                esperar_bloqueo(c, 2, listo=lambda: not h_cobro.is_alive())
        finally:
            seguir.set()
        for h in hilos:
            h.join(30)
    assert "abortada por concurrencia" not in caplog.text
    assert respuestas["cobro"].status_code == respuestas["venta"].status_code == 201
    _error(respuestas["anulacion"], 409, "venta_con_cobros")


def test_anular_venta_inexistente(nav):
    r = nav.post("/api/v1/ventas/999999/anular", {"motivo": "No existe"})
    assert r.status_code == 404


# ------------------------------------------------------------------ deuda y consultas por página
def test_ventas_pendientes_solo_bloquea_las_que_tienen_deuda(app_o, nav, engine_directo):  # noqa: F811
    _, v = _producto(nav)
    cliente = _cliente(nav, condicion="cuenta_corriente")
    cc = {"metodo_pago": "cuenta_corriente", "cliente_id": cliente}
    ids = [_ok(_venta(nav, v, **cc))["id"] for _ in range(4)]

    def cobrar(importe):
        cuerpo = {"cliente_id": cliente, "importe": importe, "metodo_pago": "efectivo"}
        return _ok(nav.post("/api/v1/cobros", cuerpo))

    def pendientes():
        """(ventas con deuda, cuántas ventas del cliente quedaron bloqueadas)."""
        with app_o.app_context():
            filas = servicio_cuentas.ventas_pendientes(db.session, cliente, bloquear=True)
            with engine_directo.connect() as otra:
                libres = otra.execute(
                    text(
                        "SELECT id FROM ventas WHERE id IN :ids FOR UPDATE SKIP LOCKED"
                    ).bindparams(bindparam("ids", ids, expanding=True))
                ).all()
                otra.rollback()
            db.session.rollback()
        return [(p["venta_id"], str(p["pendiente"])) for p in filas], len(ids) - len(libres)

    primero = cobrar("150.00")
    assert pendientes() == ([(ids[1], "50.00"), (ids[2], "100.00"), (ids[3], "100.00")], 3)
    cobrar("250.00")
    assert pendientes() == ([], 0)
    # Anular un cobro devuelve la deuda que cubría.
    _ok(nav.post(f"/api/v1/cobros/{primero['id']}/anular", {"motivo": "Cheque rechazado"}))
    assert pendientes()[0] == [(ids[0], "100.00"), (ids[1], "50.00")]
    assert _ok(nav.get(f"/api/v1/clientes/{cliente}/cuenta"))["saldo"] == "150.00"


@pytest.mark.parametrize("ruta", ["/api/v1/pedidos", "/api/v1/cobros"])
def test_listados_sin_una_consulta_por_fila(app_o, nav, ruta):
    _, v = _producto(nav, stock=100)
    for _ in range(6):
        cliente = _cliente(
            nav, condicion="cuenta_corriente", lista_precio_id=_lista(nav, v, "10.00")
        )
        _pedido(nav, v, cliente_id=cliente)
        _ok(_venta(nav, v, metodo_pago="cuenta_corriente", cliente_id=cliente))
        cobro = {"cliente_id": cliente, "importe": "4.00", "metodo_pago": "efectivo"}
        _ok(nav.post("/api/v1/cobros", cobro))
    consultas = []

    def contar(conn, cursor, statement, *resto):
        consultas.append(statement)

    with app_o.app_context():
        motor = db.engine
    event.listen(motor, "before_cursor_execute", contar)
    try:
        cantidades = []
        for por_pagina in (1, 6):
            consultas.clear()
            datos = _ok(nav.get(f"{ruta}?por_pagina={por_pagina}"))
            assert len(datos) == por_pagina
            cantidades.append(len(consultas))
    finally:
        event.remove(motor, "before_cursor_execute", contar)
    assert cantidades[0] == cantidades[1], cantidades
    assert all(d["usuario"]["nombre"] for d in datos)
    if ruta.endswith("pedidos"):
        assert all(d["cliente"]["nombre"] and d["lista"]["nombre"] for d in datos)
    else:
        assert all(d["imputaciones"][0]["importe"] == "4.00" for d in datos)


def test_conciliacion_final(engine_directo):  # noqa: F811
    with engine_directo.connect() as c:
        assert not any(conciliacion.verificar(c).values())

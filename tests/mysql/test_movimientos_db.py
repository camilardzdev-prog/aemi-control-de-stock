"""Contra MySQL 8 real: movimientos manuales, conteo físico, permisos por tipo,
trazabilidad, historial filtrable, concurrencia y conciliación."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
ZONA = ZoneInfo("America/Argentina/Buenos_Aires")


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
def app_mov(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_mov):
    nav = Navegador(app_mov)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_mov):
    nav = Navegador(app_mov)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


VARIANTES: dict[str, int] = {}


def _stock(engine, sku):
    with engine.connect() as c:
        return c.execute(
            text("SELECT stock_actual FROM variantes WHERE sku=:s"), {"s": sku}
        ).scalar()


def _cantidad_movimientos(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT COUNT(*) FROM movimientos_stock")).scalar()


def _mov(nav, tipo, items, motivo="Motivo de prueba", **kw):
    return nav.post("/api/v1/movimientos", {"tipo": tipo, "motivo": motivo, "items": items}, **kw)


def test_preparar_catalogo(admin):
    for sku, stock_inicial in (("MOV-A", 10), ("MOV-B", 5), ("MOV-C", 4), ("MOV-D", 0)):
        r = admin.post(
            "/api/v1/productos",
            {
                "nombre": f"Producto {sku}",
                "variantes": [
                    {
                        "sku": sku,
                        "precio_compra": 100,
                        "precio_venta": 200,
                        "stock_inicial": stock_inicial,
                    }
                ],
            },
        )
        assert r.status_code == 201, r.get_json()
        VARIANTES[sku] = r.get_json()["data"]["variantes"][0]["id"]


# ------------------------------------------------------------------ registro y validaciones
def test_ajuste_del_admin_queda_trazado(admin, cuentas, engine_directo):
    r = _mov(
        admin,
        "ajuste_positivo",
        [{"variante_id": VARIANTES["MOV-A"], "cantidad": 5}],
        "Mercadería encontrada en depósito",
    )
    assert r.status_code == 201, r.get_json()
    movimiento = r.get_json()["data"]["movimientos"][0]
    assert (movimiento["stock_anterior"], movimiento["stock_posterior"]) == (10, 15)
    assert _stock(engine_directo, "MOV-A") == 15
    with engine_directo.connect() as c:
        fila = c.execute(
            text("SELECT usuario_id, motivo, tipo, signo FROM movimientos_stock WHERE id=:i"),
            {"i": movimiento["id"]},
        ).one()
        auditoria = c.execute(
            text("SELECT COUNT(*) FROM auditoria WHERE accion='stock.movimiento'")
        ).scalar()
    assert tuple(fila) == (
        cuentas["admin"],
        "Mercadería encontrada en depósito",
        "ajuste_positivo",
        1,
    )
    assert auditoria == 1


@pytest.mark.parametrize("motivo", [None, "", "   ", "ab"])
def test_motivo_obligatorio(admin, engine_directo, motivo):
    antes = _cantidad_movimientos(engine_directo)
    cuerpo = {"tipo": "perdida", "items": [{"variante_id": VARIANTES["MOV-A"], "cantidad": 1}]}
    if motivo is not None:
        cuerpo["motivo"] = motivo
    r = admin.post("/api/v1/movimientos", cuerpo)
    assert r.status_code == 422 and "motivo" in r.get_json()["error"]["details"]["campos"]
    assert _cantidad_movimientos(engine_directo) == antes


@pytest.mark.parametrize("tipo", ["stock_inicial", "salida_venta", "anulacion_venta", "inventado"])
def test_tipos_no_manuales_rechazados(admin, tipo):
    r = _mov(admin, tipo, [{"variante_id": VARIANTES["MOV-A"], "cantidad": 1}])
    assert r.status_code == 422 and "tipo" in r.get_json()["error"]["details"]["campos"]


@pytest.mark.parametrize("cantidad", [0, -3, 1.5, "3", True, None])
def test_cantidades_invalidas(admin, cantidad):
    r = _mov(admin, "ajuste_positivo", [{"variante_id": VARIANTES["MOV-A"], "cantidad": cantidad}])
    assert r.status_code == 422
    assert "cantidad" in r.get_json()["error"]["details"]["campos"]["items"]["0"]


def test_variante_inexistente_o_repetida(admin):
    r = _mov(admin, "ajuste_positivo", [{"variante_id": 999999, "cantidad": 1}])
    assert (
        r.status_code == 422
        and "variante_id" in r.get_json()["error"]["details"]["campos"]["items"]["0"]
    )
    a = VARIANTES["MOV-A"]
    r = _mov(
        admin,
        "ajuste_positivo",
        [{"variante_id": a, "cantidad": 1}, {"variante_id": a, "cantidad": 2}],
    )
    assert r.status_code == 422 and "1" in r.get_json()["error"]["details"]["campos"]["items"]


def test_lote_todo_o_nada_ante_stock_insuficiente(admin, engine_directo):
    antes = (_stock(engine_directo, "MOV-A"), _stock(engine_directo, "MOV-B"))
    r = _mov(
        admin,
        "perdida",
        [
            {"variante_id": VARIANTES["MOV-A"], "cantidad": 2},
            {"variante_id": VARIANTES["MOV-B"], "cantidad": 999},
        ],
    )
    assert r.status_code == 409
    error = r.get_json()["error"]
    assert error["code"] == "stock_insuficiente"
    assert error["details"]["items"] == [
        {
            "indice": 1,
            "variante_id": VARIANTES["MOV-B"],
            "sku": "MOV-B",
            "disponible": 5,
            "solicitado": 999,
        }
    ]
    assert (_stock(engine_directo, "MOV-A"), _stock(engine_directo, "MOV-B")) == antes


def test_lote_multiple_e_idempotencia(admin, engine_directo):
    clave = str(uuid.uuid4())
    items = [
        {"variante_id": VARIANTES["MOV-B"], "cantidad": 3},
        {"variante_id": VARIANTES["MOV-D"], "cantidad": 7},
    ]
    antes = _cantidad_movimientos(engine_directo)
    r1 = _mov(admin, "devolucion_cliente", items, "Devolución ticket 0001", clave=clave)
    r2 = _mov(admin, "devolucion_cliente", items, "Devolución ticket 0001", clave=clave)
    assert r1.status_code == r2.status_code == 201 and r2.headers["Idempotent-Replayed"] == "true"
    assert _cantidad_movimientos(engine_directo) == antes + 2
    assert (_stock(engine_directo, "MOV-B"), _stock(engine_directo, "MOV-D")) == (8, 7)
    r3 = _mov(admin, "devolucion_cliente", items[:1], "Devolución ticket 0001", clave=clave)
    assert (
        r3.status_code == 409 and r3.get_json()["error"]["code"] == "clave_idempotencia_reutilizada"
    )


# ------------------------------------------------------------------ permisos del empleado
def test_empleado_registra_entrada_por_compra_con_trazabilidad(empleado, cuentas, engine_directo):
    r = _mov(
        empleado,
        "entrada_compra",
        [{"variante_id": VARIANTES["MOV-C"], "cantidad": 6}],
        "Remito 0001-00012345",
    )
    assert r.status_code == 201
    movimiento_id = r.get_json()["data"]["movimientos"][0]["id"]
    with engine_directo.connect() as c:
        usuario = c.execute(
            text("SELECT usuario_id FROM movimientos_stock WHERE id=:i"), {"i": movimiento_id}
        ).scalar()
    assert usuario == cuentas["empleado"]
    assert _stock(engine_directo, "MOV-C") == 10


@pytest.mark.parametrize(
    "tipo",
    [
        "ajuste_positivo",
        "ajuste_negativo",
        "perdida",
        "danado",
        "devolucion_cliente",
        "devolucion_proveedor",
    ],
)
def test_empleado_no_registra_ajustes(empleado, engine_directo, tipo):
    antes = _cantidad_movimientos(engine_directo)
    r = _mov(empleado, tipo, [{"variante_id": VARIANTES["MOV-C"], "cantidad": 1}])
    assert r.status_code == 403
    assert _cantidad_movimientos(engine_directo) == antes


@pytest.mark.parametrize(
    ("metodo", "url"),
    [
        ("get", "/api/v1/movimientos"),
        ("get", "/api/v1/movimientos/1"),
        ("get", "/api/v1/stock/conciliacion"),
        ("post", "/api/v1/movimientos/conteo"),
    ],
)
def test_empleado_no_ve_historial_ni_concilia(empleado, metodo, url):
    r = (
        empleado.get(url)
        if metodo == "get"
        else empleado.post(url, {"variante_id": 1, "cantidad_contada": 1, "motivo": "xxx"})
    )
    assert r.status_code == 403


# ------------------------------------------------------------------ conteo físico
def test_conteo_fisico(admin, engine_directo):
    url = "/api/v1/movimientos/conteo"
    actual = _stock(engine_directo, "MOV-C")
    r = admin.post(
        url,
        {
            "variante_id": VARIANTES["MOV-C"],
            "cantidad_contada": actual + 3,
            "motivo": "Inventario mensual",
        },
    )
    assert r.status_code == 200 and r.get_json()["data"]["diferencia"] == 3
    with engine_directo.connect() as c:
        tipo, motivo = c.execute(
            text("SELECT tipo, motivo FROM movimientos_stock WHERE id=:i"),
            {"i": r.get_json()["data"]["movimiento_id"]},
        ).one()
    assert tipo == "ajuste_positivo" and motivo == "Conteo físico: Inventario mensual"

    r = admin.post(
        url,
        {"variante_id": VARIANTES["MOV-C"], "cantidad_contada": actual + 3, "motivo": "Recuento"},
    )
    assert r.get_json()["data"]["movimiento_id"] is None and r.get_json()["data"]["diferencia"] == 0

    r = admin.post(
        url, {"variante_id": VARIANTES["MOV-C"], "cantidad_contada": 1, "motivo": "Recuento final"}
    )
    assert r.get_json()["data"]["diferencia"] == -(actual + 2)
    assert _stock(engine_directo, "MOV-C") == 1


def test_conteo_de_varios_productos(admin, empleado, engine_directo):
    url = "/api/v1/movimientos/conteos"
    a, b = VARIANTES["MOV-A"], VARIANTES["MOV-C"]
    stock_a, stock_b = _stock(engine_directo, "MOV-A"), _stock(engine_directo, "MOV-C")

    def contar(*items, motivo="Inventario", nav=admin):
        claves = ("variante_id", "cantidad_contada", "stock_visto")
        cuerpo = {"motivo": motivo, "items": [dict(zip(claves, i, strict=True)) for i in items]}
        return nav.post(url, cuerpo)

    assert contar((a, 1, stock_a), nav=empleado).status_code == 403
    for items in ([], [(a, -1, stock_a)], [(a, 1, stock_a), (a, 2, stock_a)], [(999999, 1, 1)]):
        assert contar(*items).status_code == 422, items
    assert contar((a, 1, stock_a), motivo="x" * 241).status_code == 422
    assert contar((a, 1, stock_a), motivo="  ").status_code == 422

    # Se vendió uno mientras se contaba: no se ajusta ninguno y se dice cuál cambió.
    assert _mov(admin, "perdida", [{"variante_id": b, "cantidad": 1}]).status_code == 201
    r = contar((a, stock_a + 2, stock_a), (b, stock_b, stock_b))
    error = r.get_json()["error"]
    assert r.status_code == 409 and error["code"] == "stock_cambio"
    assert error["details"]["items"] == [
        {"variante_id": b, "sku": "MOV-C", "visto": stock_b, "stock": stock_b - 1}
    ]
    assert _stock(engine_directo, "MOV-A") == stock_a

    r = contar((b, stock_b - 1, stock_b - 1), (a, stock_a + 2, stock_a), motivo="x" * 240)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()["data"]
    assert [(i["variante_id"], i["diferencia"]) for i in d["items"]] == [(b, 0), (a, 2)]
    assert d["items"][0]["movimiento_id"] is None and d["items"][1]["movimiento_id"]
    assert _stock(engine_directo, "MOV-A") == stock_a + 2
    # También queda registro de lo que se contó y coincidía.
    with engine_directo.connect() as c:
        contados = c.execute(
            text(
                "SELECT entidad_id FROM auditoria WHERE accion='stock.conteo' ORDER BY id DESC LIMIT 2"
            )
        ).scalars()
        assert {int(i) for i in contados} == {a, b}
    assert contar((b, stock_b, stock_b - 1)).get_json()["data"]["items"][0]["diferencia"] == 1


def test_variante_desactivada_solo_admite_salidas(admin, engine_directo):
    assert (
        admin.patch(f"/api/v1/variantes/{VARIANTES['MOV-C']}", {"activo": False}).status_code == 200
    )
    r = _mov(admin, "entrada_compra", [{"variante_id": VARIANTES["MOV-C"], "cantidad": 1}])
    assert r.status_code == 422
    r = _mov(
        admin, "danado", [{"variante_id": VARIANTES["MOV-C"], "cantidad": 1}], "Baja del remanente"
    )
    assert r.status_code == 201 and _stock(engine_directo, "MOV-C") == 0


# ------------------------------------------------------------------ historial
def _historial(nav, query=""):
    r = nav.get(f"/api/v1/movimientos?{query}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_historial_filtros_y_paginacion(admin, cuentas):
    todo = _historial(admin, "por_pagina=100")
    assert todo["meta"]["total"] == len(todo["data"]) >= 10
    ids = [m["id"] for m in todo["data"]]
    assert ids == sorted(ids, reverse=True)  # más recientes primero
    primero = todo["data"][-1]
    assert {
        "fecha",
        "tipo_etiqueta",
        "usuario",
        "variante",
        "producto",
        "cantidad_con_signo",
    } <= set(primero)
    assert primero["fecha"].endswith("Z")

    perdidas = _historial(admin, "tipo=perdida,danado")["data"]
    assert perdidas and {m["tipo"] for m in perdidas} <= {"perdida", "danado"}

    del_empleado = _historial(admin, f"usuario_id={cuentas['empleado']}")["data"]
    assert del_empleado and {m["usuario"]["nombre"] for m in del_empleado} == {"Cajero Prueba"}

    por_sku = _historial(admin, "q=MOV-A")["data"]
    assert por_sku and {m["variante"]["sku"] for m in por_sku} == {"MOV-A"}
    por_motivo = _historial(admin, "q=Remito 0001")["data"]
    assert [m["tipo"] for m in por_motivo] == ["entrada_compra"]

    assert _historial(admin, f"variante_id={VARIANTES['MOV-B']}")["meta"]["total"] == 2

    hoy = datetime.now(ZONA).date()
    assert _historial(admin, f"desde={hoy}&hasta={hoy}")["meta"]["total"] == todo["meta"]["total"]
    assert _historial(admin, f"desde={hoy + timedelta(days=1)}")["meta"]["total"] == 0

    pagina = _historial(admin, "por_pagina=3&pagina=2")
    assert len(pagina["data"]) == 3 and pagina["meta"]["pagina"] == 2

    detalle = admin.get(f"/api/v1/movimientos/{primero['id']}")
    assert detalle.status_code == 200 and detalle.get_json()["data"]["id"] == primero["id"]
    assert admin.get("/api/v1/movimientos/999999").status_code == 404


@pytest.mark.parametrize(
    "query",
    [
        "tipo=robado",
        "desde=2026-13-01",
        "desde=2026-02-10&hasta=2026-02-01",
        "usuario_id=abc",
        "orden=motivo",
    ],
)
def test_historial_parametros_invalidos(admin, query):
    assert admin.get(f"/api/v1/movimientos?{query}").status_code == 422


# ------------------------------------------------------------------ concurrencia
def _en_paralelo(funciones):
    resultados = [None] * len(funciones)

    def correr(i, f):
        resultados[i] = f()

    hilos = [threading.Thread(target=correr, args=(i, f)) for i, f in enumerate(funciones)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)
    return resultados


def test_lotes_concurrentes_en_orden_inverso_no_se_bloquean(app_mov, engine_directo):
    a, b = VARIANTES["MOV-A"], VARIANTES["MOV-B"]
    antes = (_stock(engine_directo, "MOV-A"), _stock(engine_directo, "MOV-B"))
    navs = [Navegador(app_mov), Navegador(app_mov)]
    for nav in navs:
        nav.login("admin@example.com", PWD_ADMIN)
    respuestas = _en_paralelo(
        [
            lambda: _mov(
                navs[0],
                "perdida",
                [{"variante_id": a, "cantidad": 1}, {"variante_id": b, "cantidad": 1}],
            ),
            lambda: _mov(
                navs[1],
                "perdida",
                [{"variante_id": b, "cantidad": 1}, {"variante_id": a, "cantidad": 1}],
            ),
        ]
    )
    assert [r.status_code for r in respuestas] == [201, 201]
    assert (_stock(engine_directo, "MOV-A"), _stock(engine_directo, "MOV-B")) == (
        antes[0] - 2,
        antes[1] - 2,
    )


def test_salidas_concurrentes_no_dejan_stock_negativo(app_mov, admin, engine_directo):
    d = VARIANTES["MOV-D"]
    admin.post(
        "/api/v1/movimientos/conteo",
        {"variante_id": d, "cantidad_contada": 3, "motivo": "Preparación"},
    )
    navs = [Navegador(app_mov) for _ in range(3)]
    for nav in navs:
        nav.login("admin@example.com", PWD_ADMIN)
    respuestas = _en_paralelo(
        [
            lambda n=n: _mov(n, "perdida", [{"variante_id": d, "cantidad": 2}], "Rotura simultánea")
            for n in navs
        ]
    )
    codigos = sorted(r.status_code for r in respuestas)
    assert codigos == [201, 409, 409]
    assert _stock(engine_directo, "MOV-D") == 1


# ------------------------------------------------------------------ conciliación
def test_conciliacion_ok_y_deteccion_de_corrupcion(admin, engine_directo):
    r = admin.get("/api/v1/stock/conciliacion")
    datos = r.get_json()["data"]
    assert r.status_code == 200 and datos["ok"] is True and datos["variantes_revisadas"] == 4

    # Simula una manipulación directa en la base (saltando los triggers) para comprobar que
    # la conciliación la detecta. Solo posible con una cuenta de administración de MySQL.
    with engine_directo.begin() as c:
        c.execute(text("DROP TRIGGER trg_variantes_bu"))
        c.execute(
            text("UPDATE variantes SET stock_actual = stock_actual + 100 WHERE sku = 'MOV-A'")
        )
    datos = admin.get("/api/v1/stock/conciliacion").get_json()["data"]
    assert datos["ok"] is False
    assert [d["sku"] for d in datos["saldos_descuadrados"]] == ["MOV-A"]
    descuadre = datos["saldos_descuadrados"][0]
    assert descuadre["stock_actual"] - descuadre["stock_calculado"] == 100

"""Bloque final contra MySQL 8 real: roles Caja/Depósito/Auditor (permisos, costos ocultos,
cierre de sesiones), datos del negocio y moneda auditados, filtros por semanas y por
entidad, anulación de compras con devoluciones compensatorias y pantallas por rol."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
PWD = {
    "cajera": "mostrador del centro sereno 2026",
    "deposito": "estanterias ordenadas y limpias 2026",
    "auditora": "control independiente anual 2026",
}
ROL = {"cajera": "caja", "deposito": "deposito", "auditora": "auditor"}
IDS: dict[str, int] = {}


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
def app_final(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


def _entrar(app, email, password):
    nav = Navegador(app)
    r = nav.login(email, password)
    assert r.status_code == 200, r.get_json()
    return nav


@pytest.fixture
def admin(app_final):
    return _entrar(app_final, "admin@example.com", PWD_ADMIN)


def _como(app, quien):
    return _entrar(app, f"{quien}@example.com", PWD[quien])


def _uno(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).scalar()


# ------------------------------------------------------------------ preparación
def test_alta_de_usuarios_con_roles_nuevos(admin):
    for quien, rol in ROL.items():
        r = admin.post(
            "/api/v1/usuarios",
            {
                "nombre": quien.capitalize(),
                "email": f"{quien}@example.com",
                "rol": rol,
                "password": PWD[quien],
            },
        )
        assert r.status_code == 201, r.get_json()
        assert r.get_json()["data"]["rol"] == rol
    r = admin.post(
        "/api/v1/usuarios",
        {
            "nombre": "Otro",
            "email": "otro@example.com",
            "rol": "gerente",
            "password": PWD["cajera"],
        },
    )
    assert r.status_code == 422


def test_catalogo_y_proveedor(admin):
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": "Yerba Final",
            "variantes": [
                {
                    "sku": "FIN-1",
                    "precio_compra": "100.00",
                    "precio_venta": "180.00",
                    "stock_inicial": 0,
                }
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    IDS["variante"] = r.get_json()["data"]["variantes"][0]["id"]
    IDS["producto"] = r.get_json()["data"]["id"]
    r = admin.post("/api/v1/proveedores", {"nombre_comercial": "Distribuidora Final"})
    IDS["proveedor"] = r.get_json()["data"]["id"]


# ------------------------------------------------------------------ permisos por rol
def test_caja_solo_vende(app_final):
    caja = _como(app_final, "cajera")
    assert caja.get("/api/v1/ventas").status_code == 200
    for ruta in (
        "/api/v1/compras",
        "/api/v1/movimientos",
        "/api/v1/informes/ventas",
        "/api/v1/auditoria",
        "/api/v1/usuarios",
    ):
        assert caja.get(ruta).status_code == 403, ruta
    detalle = caja.get(f"/api/v1/productos/{IDS['producto']}").get_json()["data"]
    assert "precio_compra" not in detalle["variantes"][0]


def test_deposito_registra_compras_sin_ver_costos(app_final, engine_directo):
    deposito = _como(app_final, "deposito")
    r = deposito.post(
        "/api/v1/compras",
        {
            "proveedor_id": IDS["proveedor"],
            "items": [{"variante_id": IDS["variante"], "cantidad": 5, "costo_unitario": "100.00"}],
        },
    )
    assert r.status_code == 201, r.get_json()
    assert "total" not in r.get_json()["data"]  # confirmación sin costos
    IDS["compra_deposito"] = r.get_json()["data"]["id"]
    assert deposito.get("/api/v1/compras").status_code == 403
    assert deposito.get("/api/v1/movimientos").status_code == 200
    assert (
        deposito.post("/api/v1/ventas", {"items": [], "metodo_pago": "efectivo"}).status_code == 403
    )
    assert (
        "precio_compra"
        not in deposito.get(f"/api/v1/variantes/{IDS['variante']}").get_json()["data"]
    )
    assert (
        _uno(engine_directo, "SELECT stock_actual FROM variantes WHERE id=:v", v=IDS["variante"])
        == 5
    )


def test_auditor_lee_todo_menos_costos(app_final, admin):
    # El admin cambia un costo: queda en la auditoría con precio de compra.
    r = admin.patch(f"/api/v1/variantes/{IDS['variante']}", {"precio_compra": "110.00"})
    assert r.status_code == 200, r.get_json()
    auditor = _como(app_final, "auditora")
    for ruta in (
        "/api/v1/ventas",
        "/api/v1/movimientos",
        "/api/v1/informes/ventas",
        "/api/v1/auditoria?semanas=1",
    ):
        assert auditor.get(ruta).status_code == 200, ruta
    for ruta in ("/api/v1/compras", "/api/v1/usuarios", "/api/v1/configuracion/negocio"):
        assert auditor.get(ruta).status_code == 403, ruta
    assert (
        auditor.post("/api/v1/ventas", {"items": [], "metodo_pago": "efectivo"}).status_code == 403
    )
    assert "margen" not in auditor.get("/api/v1/informes/ventas").get_json()["data"]["totales"]
    assert (
        "valor_inventario_costo" not in auditor.get("/api/v1/dashboard").get_json()["data"]["stock"]
    )

    registros = auditor.get("/api/v1/auditoria?semanas=1&por_pagina=100").get_json()["data"]
    texto = str(registros)
    assert "110.00" not in texto and "100.00" not in texto  # ni el costo nuevo ni el viejo
    cambio = next(a for a in registros if a["accion"] == "variante.actualizar")
    assert cambio["datos_despues"]["precio_compra"].startswith("[oculto")
    compra = next(a for a in registros if a["accion"] == "compra.crear")
    assert compra["datos_despues"]["total"].startswith("[oculto")
    # El administrador sí ve los valores reales.
    texto_admin = str(admin.get("/api/v1/auditoria?semanas=1&por_pagina=100").get_json()["data"])
    assert "110.00" in texto_admin


def test_cambio_de_rol_cierra_sesiones(app_final, admin):
    caja = _como(app_final, "cajera")
    assert caja.get("/api/v1/ventas").status_code == 200
    usuario = admin.get("/api/v1/usuarios?q=cajera").get_json()["data"][0]
    r = admin.patch(f"/api/v1/usuarios/{usuario['id']}", {"rol": "auditor"})
    assert r.status_code == 200 and r.get_json()["data"]["rol"] == "auditor"
    assert caja.get("/api/v1/ventas").status_code == 401  # su sesión ya no vale
    nueva = _como(app_final, "cajera")
    assert nueva.post("/api/v1/ventas", {"items": [], "metodo_pago": "efectivo"}).status_code == 403
    assert admin.patch(f"/api/v1/usuarios/{usuario['id']}", {"rol": "caja"}).status_code == 200


def test_siempre_queda_un_administrador(admin):
    yo = admin.get("/api/v1/usuarios?q=admin@example.com").get_json()["data"][0]
    r = admin.patch(f"/api/v1/usuarios/{yo['id']}", {"rol": "auditor"})
    assert r.status_code in (409, 422)


# ------------------------------------------------------------------ negocio y moneda
def test_datos_del_negocio_y_moneda_auditados(app_final, admin):
    r = admin.put(
        "/api/v1/configuracion/negocio", {"nombre": "Comercio Renombrado", "cuit": "20-12345678-0"}
    )
    assert r.status_code == 422 and "cuit" in r.get_json()["error"]["details"]["campos"]
    r = admin.put("/api/v1/configuracion/negocio", {"nombre": "Comercio Renombrado", "cuit": None})
    assert r.status_code == 200, r.get_json()
    r = admin.put("/api/v1/configuracion/moneda", {"codigo": "usd", "simbolo": "US$"})
    assert r.status_code == 200 and r.get_json()["data"]["codigo"] == "USD"
    assert (
        admin.put("/api/v1/configuracion/moneda", {"codigo": "PESOS", "simbolo": "$"}).status_code
        == 422
    )
    datos = admin.get("/api/v1/configuracion/negocio").get_json()["data"]
    assert (
        datos["negocio"]["nombre"] == "Comercio Renombrado" and datos["moneda"]["simbolo"] == "US$"
    )
    assert datos["moneda"]["separador_decimal"] == ","  # se conservan los demás datos
    registros = admin.get(
        "/api/v1/auditoria?semanas=1&accion=configuracion.&por_pagina=50"
    ).get_json()["data"]
    cambio = next(a for a in registros if a["accion"] == "configuracion.negocio")
    assert cambio["datos_antes"]["nombre"] == "Comercio de Prueba"
    assert cambio["datos_despues"]["nombre"] == "Comercio Renombrado"
    assert any(a["accion"] == "configuracion.moneda" for a in registros)
    empleado = _entrar(app_final, "empleado@example.com", PWD_EMPLEADO)
    assert empleado.put("/api/v1/configuracion/negocio", {"nombre": "X"}).status_code == 403
    admin.put("/api/v1/configuracion/moneda", {"codigo": "ARS", "simbolo": "$"})


# ------------------------------------------------------------------ filtros
def test_filtros_por_semanas_y_entidad(admin):
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": IDS["variante"], "cantidad": 1}], "metodo_pago": "efectivo"},
    )
    assert r.status_code == 201, r.get_json()
    venta = r.get_json()["data"]["id"]
    assert admin.get("/api/v1/ventas?semanas=1").get_json()["meta"]["total"] >= 1
    assert admin.get("/api/v1/compras?semanas=1").get_json()["meta"]["total"] >= 1
    for ruta in (
        "/api/v1/ventas?semanas=0",
        "/api/v1/compras?semanas=abc",
        "/api/v1/compras?estado=otra",
    ):
        assert admin.get(ruta).status_code == 422, ruta
    registros = admin.get(
        f"/api/v1/auditoria?entidad=venta&entidad_id={venta}&semanas=1"
    ).get_json()["data"]
    assert registros and {a["entidad_id"] for a in registros} == {venta}
    assert admin.get("/api/v1/auditoria?entidad_id=x").status_code == 422


# ------------------------------------------------------------------ anulación de compras
def _compra(admin, cantidad):
    r = admin.post(
        "/api/v1/compras",
        {
            "proveedor_id": IDS["proveedor"],
            "items": [
                {"variante_id": IDS["variante"], "cantidad": cantidad, "costo_unitario": "100.00"}
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    return r.get_json()["data"]["id"]


def test_anular_compra_devuelve_el_stock(app_final, admin, engine_directo):
    antes = _uno(
        engine_directo, "SELECT stock_actual FROM variantes WHERE id=:v", v=IDS["variante"]
    )
    compra = _compra(admin, 3)
    assert (
        _uno(engine_directo, "SELECT stock_actual FROM variantes WHERE id=:v", v=IDS["variante"])
        == antes + 3
    )
    deposito = _como(app_final, "deposito")
    assert deposito.post(f"/api/v1/compras/{compra}/anular", {"motivo": "x"}).status_code == 403
    r = admin.post(f"/api/v1/compras/{compra}/anular", {"motivo": "Mercadería rechazada"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["estado"] == "anulada"
    assert r.get_json()["data"]["anulacion"]["motivo"] == "Mercadería rechazada"
    assert (
        _uno(engine_directo, "SELECT stock_actual FROM variantes WHERE id=:v", v=IDS["variante"])
        == antes
    )
    movimiento = _uno(
        engine_directo,
        "SELECT CONCAT(tipo, ':', cantidad, ':', referencia_tipo) FROM movimientos_stock "
        "WHERE referencia_tipo='compra' AND referencia_id=:c AND tipo='devolucion_proveedor'",
        c=compra,
    )
    assert movimiento == "devolucion_proveedor:3:compra"
    r = admin.post(f"/api/v1/compras/{compra}/anular", {"motivo": "otra vez"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "compra_ya_anulada"
    assert admin.get("/api/v1/compras?estado=anulada&semanas=1").get_json()["meta"]["total"] == 1


def test_no_se_anula_si_el_stock_ya_se_vendio(admin, engine_directo):
    stock = _uno(
        engine_directo, "SELECT stock_actual FROM variantes WHERE id=:v", v=IDS["variante"]
    )
    compra = _compra(admin, 2)
    r = admin.post(
        "/api/v1/ventas",
        {
            "items": [{"variante_id": IDS["variante"], "cantidad": stock + 1}],
            "metodo_pago": "efectivo",
        },
    )
    assert r.status_code == 201, r.get_json()  # quedó 1 de las 2 que entraron
    movimientos = _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock")
    r = admin.post(f"/api/v1/compras/{compra}/anular", {"motivo": "Error de carga"})
    error = r.get_json()["error"]
    assert r.status_code == 409 and error["code"] == "stock_insuficiente"
    assert error["details"]["items"] == [
        {"variante_id": IDS["variante"], "sku": "FIN-1", "comprado": 2, "disponible": 1}
    ]
    # Todo o nada: ni movimientos nuevos ni cambio de estado.
    assert _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock") == movimientos
    assert _uno(engine_directo, "SELECT estado FROM compras WHERE id=:c", c=compra) == "confirmada"
    with engine_directo.connect() as c:
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}


# ------------------------------------------------------------------ pantallas por rol
PAGINAS = (
    "/compras",
    "/proveedores",
    "/categorias",
    "/importacion",
    "/usuarios",
    "/cuenta",
    "/configuracion",
)


def test_pantallas_del_administrador(admin):
    for ruta in PAGINAS:
        r = admin.get(ruta)
        assert r.status_code == 200, ruta
        html = r.get_data(as_text=True)
        assert "<script>" not in html and "style=" not in html  # CSP estricta: nada inline


def test_menu_y_pantallas_segun_rol(app_final):
    caja = _como(app_final, "cajera")
    html = caja.get("/cuenta").get_data(as_text=True)
    assert 'href="/ventas"' in html and 'href="/cuenta"' in html
    for oculto in (
        'href="/compras"',
        'href="/usuarios"',
        'href="/configuracion"',
        'href="/informes"',
    ):
        assert oculto not in html, oculto
    assert "Caja" in html  # rol visible en el encabezado
    for ruta in ("/compras", "/usuarios", "/categorias", "/importacion"):
        assert caja.get(ruta).status_code == 403, ruta
    deposito = _como(app_final, "deposito")
    assert deposito.get("/compras").status_code == 200
    assert deposito.get("/proveedores").status_code == 200
    auditor = _entrar(app_final, "auditora@example.com", PWD["auditora"])
    html = auditor.get("/auditoria").get_data(as_text=True)
    assert 'href="/informes"' in html and 'href="/compras"' not in html

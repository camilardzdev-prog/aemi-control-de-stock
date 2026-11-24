"""Avisos por correo (modo seguro), auditoría por semanas y retención, contra MySQL real."""

from __future__ import annotations

import email
from email import policy
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"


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
def app_adm(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)  # MAIL_MODO por defecto fuera de producción: "archivo"
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_adm):
    nav = Navegador(app_adm)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_adm):
    nav = Navegador(app_adm)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _eml(app) -> list[Path]:
    carpeta = Path(app.instance_path) / "correos"
    return sorted(carpeta.glob("*.eml")) if carpeta.exists() else []


def test_preparar_datos(admin):
    proveedor = admin.post(
        "/api/v1/proveedores",
        {"nombre_comercial": "Proveedor Uno", "email": "compras@proveedor.example"},
    )
    assert proveedor.status_code == 201
    for sku, stock, minimo in (("AV-1", 0, 2), ("AV-2", 1, 3), ("AV-3", 9, 1)):
        r = admin.post(
            "/api/v1/productos",
            {
                "nombre": f"Producto <b>{sku}</b>",
                "variantes": [
                    {
                        "sku": sku,
                        "precio_compra": 100,
                        "precio_venta": 200,
                        "stock_inicial": stock,
                        "stock_minimo": minimo,
                    }
                ],
            },
        )
        assert r.status_code == 201
        admin.post(
            f"/api/v1/proveedores/{proveedor.get_json()['data']['id']}/productos",
            {"producto_id": r.get_json()["data"]["id"]},
        )


def test_estado_de_correo_sin_secretos(admin):
    datos = admin.get("/api/v1/configuracion/correo").get_json()["data"]
    assert datos["correo"]["modo"] == "archivo" and datos["correo"]["envia_correos_reales"] is False
    assert "password" not in str(datos).lower() or "password" not in datos["correo"]
    assert datos["avisos"] == {"activo": False, "destinatarios_stock": [], "responder_a": None}


def test_configurar_avisos_valida_emails(admin, engine_directo):
    r = admin.put(
        "/api/v1/configuracion/avisos",
        {"activo": True, "destinatarios_stock": ["no-es-email"], "responder_a": None},
    )
    assert r.status_code == 422
    r = admin.put(
        "/api/v1/configuracion/avisos",
        {
            "activo": True,
            "destinatarios_stock": ["Dueno@Negocio.example", "caja@negocio.example"],
            "responder_a": "dueno@negocio.example",
        },
    )
    assert r.status_code == 200 and r.get_json()["data"]["destinatarios_stock"] == [
        "dueno@negocio.example",
        "caja@negocio.example",
    ]


def test_vista_previa_y_envio_en_modo_archivo(app_adm, admin, engine_directo):
    previa = admin.get("/api/v1/avisos/stock/vista-previa").get_json()["data"]
    assert previa["hay_aviso"] and "1 agotado(s) y 1 con stock bajo" in previa["asunto"]
    assert "AV-1" in previa["texto"] and "AV-3" not in previa["texto"]
    assert "&lt;b&gt;" in previa["html"] and "<b>AV-1</b>" not in previa["html"]  # HTML escapado
    assert "precio" not in previa["texto"].lower()  # sin costos ni precios

    antes = _eml(app_adm)
    r = admin.post("/api/v1/avisos/stock/enviar", {})
    datos = r.get_json()["data"]
    assert r.status_code == 200 and datos == {
        **datos,
        "modo": "archivo",
        "enviado": False,
        "destinatarios": 2,
    }
    nuevos = [p for p in _eml(app_adm) if p not in antes]
    assert len(nuevos) == 1
    mensaje = email.message_from_bytes(nuevos[0].read_bytes(), policy=policy.default)
    assert (
        mensaje["Bcc"] and "dueno@negocio.example" in mensaje["Bcc"]
    )  # destinatarios ocultos entre sí
    assert mensaje["Reply-To"] == "dueno@negocio.example"
    with engine_directo.connect() as c:
        assert (
            c.execute(text("SELECT COUNT(*) FROM auditoria WHERE accion='aviso.stock'")).scalar()
            == 1
        )


def test_pedido_de_reposicion_al_proveedor(app_adm, admin, engine_directo):
    proveedor = (
        engine_directo.connect().execute(text("SELECT id FROM proveedores LIMIT 1")).scalar()
    )
    previa = admin.get(f"/api/v1/avisos/reposicion/{proveedor}/vista-previa").get_json()["data"]
    assert previa["destinatarios"] == ["compras@proveedor.example"]
    assert "AV-3" not in previa["texto"]  # stock normal: no se pide
    assert "cantidad: 4" in previa["texto"] and "cantidad: 5" in previa["texto"]  # 2x2-0 y 2x3-1
    assert admin.post(f"/api/v1/avisos/reposicion/{proveedor}/enviar", {}).status_code == 200
    sin_email = admin.post("/api/v1/proveedores", {"nombre_comercial": "Sin Email"}).get_json()[
        "data"
    ]["id"]
    assert admin.get(f"/api/v1/avisos/reposicion/{sin_email}/vista-previa").status_code == 422


def test_empleado_no_configura_ni_envia_ni_ve_auditoria(empleado):
    for url in (
        "/api/v1/configuracion/correo",
        "/api/v1/avisos/stock/vista-previa",
        "/api/v1/auditoria",
        "/api/v1/configuracion/retencion",
    ):
        assert empleado.get(url).status_code == 403
    assert empleado.post("/api/v1/avisos/stock/enviar", {}).status_code == 403


def test_auditoria_filtrable_por_semanas(admin, cuentas):
    r = admin.get("/api/v1/auditoria?semanas=1&por_pagina=100").get_json()
    acciones = {a["accion"] for a in r["data"]}
    assert {"sistema.instalar", "producto.crear", "avisos.configurar", "aviso.stock"} <= acciones
    assert all(a["fecha"].endswith("Z") for a in r["data"])
    productos = admin.get("/api/v1/auditoria?accion=producto.&semanas=4").get_json()["data"]
    assert productos and {a["accion"] for a in productos} == {"producto.crear"}
    assert admin.get(f"/api/v1/auditoria?usuario_id={cuentas['admin']}").status_code == 200
    for invalido in (
        "semanas=0",
        "semanas=9999",
        "semanas=abc",
        "desde=2026-02-10&hasta=2026-02-01",
    ):
        assert admin.get(f"/api/v1/auditoria?{invalido}").status_code == 422
    assert admin.get("/api/v1/movimientos?semanas=2").status_code == 200


def test_auditoria_nunca_guarda_contrasenas(admin, engine_directo):
    with engine_directo.connect() as c:
        textos = " ".join(
            str(f[0]) + str(f[1])
            for f in c.execute(text("SELECT datos_antes, datos_despues FROM auditoria"))
        )
    assert PWD_ADMIN not in textos and PWD_EMPLEADO not in textos and "$argon2" not in textos


def test_retencion_configurable_y_depuracion(admin, engine_directo):
    actual = admin.get("/api/v1/configuracion/retencion").get_json()["data"]
    assert actual["idempotencia_dias"] == 30 and "auditoria" in actual["nunca_se_borran"]
    assert admin.put("/api/v1/configuracion/retencion", {"idempotencia_dias": 0}).status_code == 422
    assert admin.put("/api/v1/configuracion/retencion", {"auditoria_dias": 10}).status_code == 422
    assert admin.put("/api/v1/configuracion/retencion", {"idempotencia_dias": 1}).status_code == 200
    with engine_directo.begin() as c:
        c.execute(text("UPDATE idempotencia SET creado_en = UTC_TIMESTAMP(6) - INTERVAL 5 DAY"))
        total = c.execute(text("SELECT COUNT(*) FROM idempotencia")).scalar()
        auditoria_antes = c.execute(text("SELECT COUNT(*) FROM auditoria")).scalar()
    simulacion = admin.post(
        "/api/v1/configuracion/retencion/depurar?simular=1", {}, idempotente=False
    ).get_json()["data"]
    assert simulacion["claves_idempotencia"] == total and simulacion["simulacion"] is True
    r = admin.post("/api/v1/configuracion/retencion/depurar", {}, idempotente=False).get_json()[
        "data"
    ]
    assert r["claves_idempotencia"] == total
    with engine_directo.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM idempotencia")).scalar() == 0
        assert (
            c.execute(text("SELECT COUNT(*) FROM auditoria")).scalar() > auditoria_antes
        )  # nada de auditoría se borra

"""Entrega de correos: resultado de cada envío, reintentos seguros y avisos completos.

Todo sale hacia un servidor SMTP simulado en 127.0.0.1 (tests/smtp_simulado.py)."""

from __future__ import annotations

import threading
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, select, text

from app.config import engine_options
from app.extensions import db
from app.models import Auditoria
from app.services import avisos, correo, resumen_diario, salida_correo
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas
from tests.smtp_simulado import ServidorSMTP

pytestmark = pytest.mark.mysql

PWD = "frase segura del responsable 2026"
PRUEBA = "/api/v1/configuracion/correo/prueba"
RESUMEN = "/api/v1/resumen-diario/enviar"
ADMIN, EMPLEADO, OTRO = "admin@example.com", "empleado@example.com", "otro@example.com"
_dias = iter(range(2, 300))


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(url_base_temporal, password_admin=PWD, password_empleado=PWD + " b")


@pytest.fixture
def app_e(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def nav(app_e):
    n = Navegador(app_e)
    assert n.login(ADMIN, PWD).status_code == 200
    return n


@pytest.fixture
def smtp(app_e):
    servidor = ServidorSMTP()
    servidor.configurar(app_e)
    yield servidor
    servidor.cerrar()


@pytest.fixture
def fecha(app_e):
    """Un día distinto por prueba: cada una empieza sin envíos."""
    with app_e.app_context():
        return resumen_diario.dia_por_defecto(db.session) - timedelta(days=next(_dias))


def _auditoria(app, *acciones):
    with app.app_context():
        return db.session.scalars(
            select(Auditoria).where(Auditoria.accion.in_(acciones)).order_by(Auditoria.id)
        ).all()


def _datos(r):
    assert r.status_code == 200, r.get_json()
    return r.get_json()["data"]


def test_preparacion(nav):
    _datos_ok = nav.post(
        "/api/v1/usuarios",
        {"nombre": "Otro", "email": OTRO, "rol": "empleado", "password": PWD + " c"},
    )
    assert _datos_ok.status_code == 201
    _datos(
        nav.put(
            "/api/v1/configuracion/resumen-diario",
            {"activo": True, "destinatarios": [ADMIN, EMPLEADO, OTRO]},
        )
    )
    _datos(
        nav.put(
            "/api/v1/configuracion/avisos",
            {"activo": True, "destinatarios_stock": [ADMIN, EMPLEADO], "responder_a": None},
        )
    )


# ------------------------------------------------------------------ reintento con la clave
def test_fallo_confirmado_permite_reintentar_con_la_misma_clave(app_e, nav, smtp):
    smtp.corte = "antes_de_data"
    r = nav.post(PRUEBA, {"para": "x@example.com"}, clave="confirmado-1")
    assert r.status_code == 503 and r.get_json()["error"]["code"] == "sin_conexion_smtp"
    assert _auditoria(app_e, "aviso.prueba")[-1].datos_despues["estado"] == "fallido"
    smtp.corte = None
    assert _datos(nav.post(PRUEBA, {"para": "x@example.com"}, clave="confirmado-1"))["enviado"]
    assert smtp.recibidos == [["x@example.com"]]


def test_entrega_incierta_no_se_repite(app_e, nav, smtp):
    smtp.corte = "tras_data"
    r = nav.post(PRUEBA, {"para": "x@example.com"}, clave="incierto-01")
    assert r.status_code == 503 and r.get_json()["error"]["code"] == "entrega_incierta"
    assert _auditoria(app_e, "aviso.prueba")[-1].datos_despues["estado"] == "incierto"
    smtp.corte = None
    r = nav.post(PRUEBA, {"para": "x@example.com"}, clave="incierto-01")
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "correo_pendiente"
    assert len(smtp.recibidos) == 1  # el único es el que quedó en duda


# ------------------------------------------------------------------ resumen diario
def test_falla_la_segunda_audiencia_y_se_reintenta_solo_esa(nav, smtp, fecha):
    smtp.rechazados = {EMPLEADO, OTRO}
    datos = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))
    assert datos["enviado"] is True
    con, sin = datos["envios"]
    assert (con["audiencia"], con["estado"], con["aceptados"]) == ("con_costos", "enviado", 1)
    assert (sin["estado"], sin["aceptados"], sin["error"]) == (
        "fallido",
        0,
        "destinatario_rechazado",
    )

    smtp.rechazados = set()
    datos = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))
    assert [e["audiencia"] for e in datos["envios"]] == ["sin_costos"]
    assert smtp.recibidos == [[ADMIN], [EMPLEADO, OTRO]]

    datos = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))
    assert "ya se envió" in datos["motivo"] and datos["puede_forzar"] is True
    assert len(smtp.recibidos) == 2


def test_entrega_parcial_solo_reintenta_al_rechazado(app_e, nav, smtp, fecha):
    smtp.rechazados = {OTRO}
    _, sin = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))["envios"]
    assert sin["estado"] == "parcial" and sin["rechazados"] == [{"email": OTRO, "codigo": 550}]
    registro = _auditoria(app_e, resumen_diario.ACCION)[-1].datos_despues
    assert len(registro["usuarios"]) == 2 and len(registro["recibieron"]) == 1
    smtp.rechazados = set()
    nav.post(RESUMEN, {"fecha": fecha.isoformat()})
    assert smtp.recibidos == [[ADMIN], [EMPLEADO], [OTRO]]


def test_audiencia_incierta_no_se_reenvia_sola(nav, smtp, fecha, monkeypatch):
    original = correo.enviar

    def segunda_incierta(mensaje):
        smtp.corte = "tras_data" if EMPLEADO in mensaje.destinatarios else None
        return original(mensaje)

    monkeypatch.setattr(correo, "enviar", segunda_incierta)
    datos = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))
    assert [e["estado"] for e in datos["envios"]] == ["enviado", "incierto"]
    monkeypatch.undo()
    smtp.corte = None
    datos = _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))
    assert datos["enviado"] is False and "incierto" in datos["motivo"]
    assert len(smtp.recibidos) == 2

    # Un reenvío forzado que falla no aclara la duda anterior; uno que llega, sí.
    smtp.rechazados = {EMPLEADO, OTRO}
    _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat(), "forzar": True}))
    smtp.rechazados = set()
    assert "incierto" in _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))["motivo"]
    _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat(), "forzar": True}))
    assert "ya se envió" in _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))["motivo"]


def test_corte_del_proceso_entre_dos_envios(app_e, nav, smtp, fecha, monkeypatch):
    """Se cae todo después del primer correo: el resultado del primero ya estaba guardado."""
    original = salida_correo._despachar_uno

    def caida(mensaje):
        if EMPLEADO in mensaje.destinatarios:
            raise KeyboardInterrupt
        return original(mensaje)

    monkeypatch.setattr(salida_correo, "_despachar_uno", caida)
    with app_e.app_context(), pytest.raises(KeyboardInterrupt):
        salida_correo.ejecutar_consola(lambda s: resumen_diario.enviar(s, fecha))
    monkeypatch.undo()
    with app_e.app_context():
        estado = resumen_diario.estado_del_dia(db.session, fecha)
    assert len(estado.recibido) == 1 and len(estado.incierto) == 2
    assert _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))["enviado"] is False
    assert smtp.recibidos == [[ADMIN]]


@pytest.mark.parametrize(
    ("registros", "motivo"),
    [
        ([("aviso.reserva_resumen", None)], "incierto"),
        (
            [("aviso.reserva_resumen", None), ("aviso.resumen_diario", {"envios": []})],
            "ya se envió",
        ),
    ],
)
def test_registros_de_la_version_anterior(app_e, nav, smtp, fecha, registros, motivo):
    with app_e.app_context():
        for accion, datos in registros:
            db.session.add(
                Auditoria(
                    accion=accion,
                    entidad=resumen_diario.CLAVE,
                    entidad_id=int(fecha.strftime("%Y%m%d")),
                    datos_despues=datos,
                )
            )
            db.session.flush()
        db.session.commit()
    assert motivo in _datos(nav.post(RESUMEN, {"fecha": fecha.isoformat()}))["motivo"]
    assert smtp.recibidos == []


def test_consola_informa_el_fallo_parcial(app_e, smtp, fecha):
    smtp.rechazados = {EMPLEADO, OTRO}
    r = app_e.test_cli_runner().invoke(
        args=["stock", "resumen-diario", "--fecha", fecha.isoformat()]
    )
    assert r.exit_code == 1
    assert "con_costos: 1 destinatario(s), modo smtp, enviado" in r.output
    assert "NO enviado (destinatario_rechazado)" in r.output


# ------------------------------------------------------------------ aviso de stock
def _cargar_alertas(app):
    """600 agotados sin proveedor y 520 de un proveedor, menos urgentes que los anteriores."""
    with app.app_context():
        c = db.session
        c.execute(text("SET SESSION cte_max_recursion_depth = 5000"))
        c.execute(text("INSERT INTO proveedores (nombre_comercial, email) VALUES ('Prov', 'prov@example.com')"))  # fmt: skip
        prov = c.scalar(text("SELECT MAX(id) FROM proveedores"))
        serie = "WITH RECURSIVE n AS (SELECT 1 i UNION ALL SELECT i + 1 FROM n WHERE i < 1120) "
        c.execute(text("INSERT INTO productos (nombre) " + serie + "SELECT CONCAT('Alerta ', LPAD(i, 4, '0')) FROM n"))  # fmt: skip
        c.execute(
            text(
                "INSERT INTO variantes (producto_id, sku, precio_compra, precio_venta, stock_minimo) "
                "SELECT id, CONCAT('AL-', RIGHT(nombre, 4)), 1, 2, "
                "IF(RIGHT(nombre, 4) <= '0600', 50, 5) FROM productos WHERE nombre LIKE 'Alerta %'"
            )
        )
        c.execute(
            text(
                "INSERT INTO producto_proveedor (producto_id, proveedor_id) "
                "SELECT id, :p FROM productos WHERE nombre LIKE 'Alerta %' AND RIGHT(nombre, 4) > '0600'"
            ),
            {"p": prov},
        )
        c.commit()
        return prov


def test_avisos_con_mas_de_500_alertas(app_e, nav):
    prov = _cargar_alertas(app_e)
    pedido = _datos(nav.get(f"/api/v1/avisos/reposicion/{prov}/vista-previa"))["texto"]
    assert pedido.count("- Alerta") == 520 and "Alerta 0600" not in pedido

    general = _datos(nav.get("/api/v1/avisos/stock/vista-previa"))
    assert "1120 agotado(s)" in general["asunto"]
    assert general["texto"].count("- Alerta") == avisos.MAX_ALERTAS
    for parte in (general["texto"], general["html"]):
        assert "Faltan 620" in parte


def test_aviso_programado_simultaneo_sale_una_vez(app_e, smtp, url_base_temporal):
    """Dos tareas a la vez, con el bloqueo retenido para que se crucen de verdad."""
    salidas = []

    def tarea():
        salidas.append(app_e.test_cli_runner().invoke(args=["stock", "avisar-stock"]))

    directo = create_engine(url_base_temporal, connect_args=engine_options()["connect_args"])
    hilos = [threading.Thread(target=tarea) for _ in range(2)]
    with directo.begin() as c:
        assert c.execute(text("SELECT clave FROM configuracion WHERE clave='avisos' FOR UPDATE")).first()  # fmt: skip
        for h in hilos:
            h.start()
        threading.Event().wait(0.6)
    for h in hilos:
        h.join(30)
    directo.dispose()
    assert [s.exit_code for s in salidas] == [0, 0], [s.output for s in salidas]
    assert smtp.recibidos == [[ADMIN, EMPLEADO]]
    correr = app_e.test_cli_runner().invoke
    assert "ya se envió" in correr(args=["stock", "avisar-stock"]).output
    # Un reenvío forzado que falla no hace que la tarea vuelva a mandar el que ya salió.
    smtp.corte = "antes_de_data"
    assert correr(args=["stock", "avisar-stock", "--forzar"]).exit_code == 1
    smtp.corte = None
    assert "ya se envió" in correr(args=["stock", "avisar-stock"]).output
    assert "enviado, 2" in correr(args=["stock", "avisar-stock", "--forzar"]).output
    assert len(smtp.recibidos) == 2
    assert [a.accion for a in _auditoria(app_e, avisos.ACCION_STOCK, avisos.RESERVA_STOCK)] == [
        avisos.RESERVA_STOCK,
        avisos.ACCION_STOCK,
    ] * 3


def test_aviso_programado_distingue_fallido_de_incierto(app_e, smtp, monkeypatch):
    from app.services import informes

    hoy = informes.hoy_local(ZoneInfo("America/Argentina/Buenos_Aires"))
    monkeypatch.setattr(informes, "hoy_local", lambda zona: hoy + timedelta(days=1))
    correr = app_e.test_cli_runner().invoke
    smtp.corte = "antes_de_data"
    assert correr(args=["stock", "avisar-stock"]).exit_code == 1
    smtp.corte = "tras_data"
    r = correr(args=["stock", "avisar-stock"])
    assert r.exit_code == 1 and "entrega_incierta" in r.output
    smtp.corte = None
    r = correr(args=["stock", "avisar-stock"])
    assert r.exit_code == 0 and "sin confirmar" in r.output
    assert len(smtp.recibidos) == 1
    # Tampoco un reenvío forzado que falla aclara la duda anterior.
    smtp.corte = "antes_de_data"
    assert correr(args=["stock", "avisar-stock", "--forzar"]).exit_code == 1
    smtp.corte = None
    assert "sin confirmar" in correr(args=["stock", "avisar-stock"]).output
    assert len(smtp.recibidos) == 1

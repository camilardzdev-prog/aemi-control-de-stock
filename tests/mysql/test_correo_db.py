"""Contra MySQL 8 real: correo de prueba (API y consola), errores claros, bloqueo de
envíos reales fuera de producción y resumen diario con costos solo para administradores.

Todo corre con MAIL_MODO=archivo (los correos se guardan en la carpeta temporal de la
prueba) o con un SMTP falso: ningún test se conecta a un servidor de correo real.
"""

from __future__ import annotations

import smtplib
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import Auditoria
from app.services import resumen_diario
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
PWD_TERCERO = "mostrador nocturno seguro 2026"
APP_PASSWORD = "abcdefghijklmnop"  # ficticia


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(
        url_base_temporal, password_admin=PWD_ADMIN, password_empleado=PWD_EMPLEADO
    )


@pytest.fixture
def app_correo(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    assert app.config["MAIL_MODO"] == "archivo"  # fuera de producción, nada sale del equipo
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_correo):
    nav = Navegador(app_correo)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_correo):
    nav = Navegador(app_correo)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _correos(app) -> list:
    carpeta = Path(app.instance_path) / "correos"
    archivos = sorted(carpeta.glob("*.eml")) if carpeta.is_dir() else []
    return [BytesParser(policy=policy.default).parsebytes(a.read_bytes()) for a in archivos]


def _texto(mensaje) -> str:
    return mensaje.get_body(preferencelist=("plain",)).get_content()


# ------------------------------------------------------------------ correo de prueba
def test_prueba_en_modo_archivo_no_envia_y_queda_auditada(app_correo, admin):
    r = admin.post("/api/v1/configuracion/correo/prueba", {"para": "Destino@Example.com"})
    assert r.status_code == 200, r.get_json()
    datos = r.get_json()["data"]
    assert (datos["modo"], datos["enviado"]) == ("archivo", False) and datos["archivo"]
    [guardado] = _correos(app_correo)
    assert guardado["To"] == "destino@example.com" and "Prueba de correo" in guardado["Subject"]
    assert "Responsable Prueba" in _texto(guardado)
    with app_correo.app_context():
        acciones = db.session.scalars(
            select(Auditoria.accion).where(Auditoria.accion == "aviso.prueba")
        ).all()
    assert acciones == ["aviso.prueba"]


def test_prueba_valida_email_y_permiso(admin, empleado):
    r = admin.post("/api/v1/configuracion/correo/prueba", {"para": "no-es-un-email"})
    assert r.status_code == 422 and "para" in r.get_json()["error"]["details"]["campos"]
    r = empleado.post("/api/v1/configuracion/correo/prueba", {"para": "x@example.com"})
    assert r.status_code == 403


class _SMTPQueRechaza:
    conexiones = 0

    def __init__(self, *args, **kwargs):
        type(self).conexiones += 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, usuario, password):
        raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

    def send_message(self, mensaje):  # pragma: no cover - nunca llega
        raise AssertionError("no debería enviar")


def _smtp_gmail(app, monkeypatch, *, permitir: bool):
    _SMTPQueRechaza.conexiones = 0
    monkeypatch.setattr(smtplib, "SMTP", _SMTPQueRechaza)
    app.config.update(
        MAIL_MODO="smtp",
        MAIL_PERMITIR_ENVIO_REAL=permitir,
        MAIL_SMTP_HOST="smtp.gmail.com",
        MAIL_SMTP_USUARIO="avisos@example.com",
        MAIL_SMTP_PASSWORD=APP_PASSWORD,
        MAIL_REMITENTE="avisos@example.com",
    )


def test_prueba_con_contrasena_de_aplicacion_rechazada(app_correo, admin, monkeypatch):
    _smtp_gmail(app_correo, monkeypatch, permitir=True)
    r = admin.post("/api/v1/configuracion/correo/prueba", {"para": "x@example.com"})
    error = r.get_json()["error"]
    assert r.status_code == 503 and error["code"] == "credenciales_invalidas"
    assert "contraseña de aplicación" in error["message"]
    assert APP_PASSWORD not in r.get_data(as_text=True)
    assert _SMTPQueRechaza.conexiones == 1


def test_envio_real_bloqueado_fuera_de_produccion(app_correo, admin, monkeypatch):
    _smtp_gmail(app_correo, monkeypatch, permitir=False)
    r = admin.post("/api/v1/configuracion/correo/prueba", {"para": "x@example.com"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "envio_real_bloqueado"
    assert _SMTPQueRechaza.conexiones == 0  # ni siquiera se conectó


def test_estado_del_correo_con_advertencias(app_correo, admin):
    app_correo.config.update(
        MAIL_SMTP_HOST="smtp.gmail.com",
        MAIL_SMTP_USUARIO="avisos@example.com",
        MAIL_SMTP_PASSWORD=APP_PASSWORD,
        MAIL_REMITENTE="ventas@example.com",
    )
    estado = admin.get("/api/v1/configuracion/correo").get_json()["data"]["correo"]
    assert estado["proveedor"] == "gmail" and estado["advertencias"]
    assert APP_PASSWORD not in str(estado)


def test_consola_probar_correo(app_correo):
    runner = app_correo.test_cli_runner()
    r = runner.invoke(args=["stock", "probar-correo", "--para", "consola@example.com"])
    assert r.exit_code == 0, r.output
    assert "Modo: archivo" in r.output and "no se envió" in r.output
    r = runner.invoke(args=["stock", "probar-correo", "--para", "invalido"])
    assert r.exit_code == 1 and "No se pudo enviar" in r.output


# ------------------------------------------------------------------ resumen diario
def _hoy(app):
    with app.app_context():
        return resumen_diario.dia_por_defecto(db.session) + timedelta(days=1)


def test_carga_ventas_del_dia(admin):
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": "Remera Resumen",
            "variantes": [
                {
                    "sku": "RES-1",
                    "precio_compra": "60.00",
                    "precio_venta": "100.00",
                    "stock_inicial": 10,
                }
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    variante = r.get_json()["data"]["variantes"][0]["id"]
    r = admin.post(
        "/api/v1/ventas",
        {"items": [{"variante_id": variante, "cantidad": 2}], "metodo_pago": "efectivo"},
    )
    assert r.status_code == 201, r.get_json()
    r = admin.post(
        "/api/v1/usuarios",
        {
            "nombre": "Turno Noche",
            "email": "tercero@example.com",
            "rol": "empleado",
            "password": PWD_TERCERO,
        },
    )
    assert r.status_code == 201, r.get_json()


def test_destinatarios_solo_usuarios_activos(admin):
    r = admin.put(
        "/api/v1/configuracion/resumen-diario",
        {"activo": True, "destinatarios": ["externo@example.com", "admin@example.com"]},
    )
    assert r.status_code == 422
    assert "externo@example.com" in str(r.get_json()["error"]["details"])
    r = admin.put(
        "/api/v1/configuracion/resumen-diario",
        {
            "activo": True,
            "destinatarios": ["ADMIN@example.com", "empleado@example.com", "tercero@example.com"],
        },
    )
    assert r.status_code == 200, r.get_json()
    datos = admin.get("/api/v1/configuracion/resumen-diario").get_json()["data"]
    assert datos["audiencias"] == {
        "con_costos": ["admin@example.com"],
        "sin_costos": ["empleado@example.com", "tercero@example.com"],
    }


def test_vista_previa_separa_costos_por_rol(app_correo, admin):
    hoy = _hoy(app_correo)
    r = admin.get(f"/api/v1/resumen-diario/vista-previa?fecha={hoy.isoformat()}")
    assert r.status_code == 200, r.get_json()
    mensajes = {m["audiencia"]: m for m in r.get_json()["data"]["mensajes"]}
    con, sin = mensajes["con_costos"], mensajes["sin_costos"]
    assert con["destinatarios"] == ["admin@example.com"]
    assert "Ventas confirmadas: 1" in con["texto"] and "$ 200,00" in con["texto"]
    assert "Margen: $ 80,00" in con["texto"] and "Costo de lo vendido: $ 120,00" in con["texto"]
    assert "Remera Resumen" in sin["texto"] and "$ 200,00" in sin["texto"]
    for prohibido in ("Margen", "Costo", "margen", "120,00", "80,00"):
        assert prohibido not in sin["texto"], prohibido
    futuro = (hoy + timedelta(days=2)).isoformat()
    assert admin.get(f"/api/v1/resumen-diario/vista-previa?fecha={futuro}").status_code == 422


def test_envio_una_vez_por_dia_y_correos_separados(app_correo, admin):
    hoy = _hoy(app_correo).isoformat()
    r = admin.post("/api/v1/resumen-diario/enviar", {"fecha": hoy})
    assert r.status_code == 200, r.get_json()
    assert [e["destinatarios"] for e in r.get_json()["data"]["envios"]] == [1, 2]
    correos = [c for c in _correos(app_correo) if "Ventas del" in c["Subject"]]
    assert len(correos) == 2
    para_admin = next(c for c in correos if c["To"] == "admin@example.com")
    para_resto = next(c for c in correos if c["To"] != "admin@example.com")
    assert "Margen" in _texto(para_admin)
    assert "Margen" not in _texto(para_resto) and "Costo" not in _texto(para_resto)
    # El administrador no figura en el correo sin costos ni al revés (copia oculta por audiencia)
    assert "admin@example.com" not in str(para_resto["Bcc"])
    assert set(str(para_resto["Bcc"]).replace(" ", "").split(",")) == {
        "empleado@example.com",
        "tercero@example.com",
    }

    r = admin.post("/api/v1/resumen-diario/enviar", {"fecha": hoy})
    assert (
        r.get_json()["data"]["enviado"] is False and "ya se envió" in r.get_json()["data"]["motivo"]
    )
    r = admin.post("/api/v1/resumen-diario/enviar", {"fecha": hoy, "forzar": True})
    assert r.status_code == 200 and len(r.get_json()["data"]["envios"]) == 2


def test_usuario_desactivado_deja_de_recibirlo(app_correo, admin):
    usuarios = admin.get("/api/v1/usuarios?q=tercero").get_json()["data"]
    r = admin.patch(f"/api/v1/usuarios/{usuarios[0]['id']}", {"activo": False})
    assert r.status_code == 200, r.get_json()
    audiencias = admin.get("/api/v1/configuracion/resumen-diario").get_json()["data"]["audiencias"]
    assert audiencias["sin_costos"] == ["empleado@example.com"]


def test_consola_resumen_diario(app_correo):
    runner = app_correo.test_cli_runner()
    hoy = _hoy(app_correo).isoformat()
    r = runner.invoke(args=["stock", "resumen-diario", "--fecha", hoy])
    assert r.exit_code == 0, r.output
    assert "ya se envió" in r.output
    r = runner.invoke(args=["stock", "resumen-diario", "--fecha", hoy, "--forzar"])
    assert r.exit_code == 0 and "con_costos: 1 destinatario(s), modo archivo" in r.output


def test_consola_resumen_desactivado(app_correo, admin):
    r = admin.put(
        "/api/v1/configuracion/resumen-diario",
        {"activo": False, "destinatarios": ["admin@example.com"]},
    )
    assert r.status_code == 200
    r = app_correo.test_cli_runner().invoke(args=["stock", "resumen-diario"])
    assert r.exit_code == 0 and "desactivado" in r.output


def test_resumen_respeta_correo_desactivado(app_correo, admin):
    app_correo.config["MAIL_MODO"] = "desactivado"
    ayer = (_hoy(app_correo) - timedelta(days=1)).isoformat()
    r = admin.post("/api/v1/resumen-diario/enviar", {"fecha": ayer})
    datos = r.get_json()["data"]
    assert datos["enviado"] is False and "desactivado" in datos["motivo"]
    # No cuenta como enviado: cuando se active el correo, ese día se puede enviar.
    with app_correo.app_context():
        estado = resumen_diario.estado_del_dia(db.session, _hoy(app_correo) - timedelta(days=1))
        assert not estado.recibido


def test_dos_envios_con_la_misma_clave_y_reintento_de_auditoria(app_correo, admin, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from sqlalchemy.exc import OperationalError

    from app.services import auditoria, correo

    otro = Navegador(app_correo)
    assert otro.login("admin@example.com", PWD_ADMIN).status_code == 200
    ruta = "/api/v1/configuracion/correo/prueba"
    datos = {"para": "prueba@example.com"}
    clave = "prueba-correo-concurrente"
    iniciado, continuar = Event(), Event()
    enviar, registrar = correo.enviar, auditoria.registrar
    intentos = []

    def lento(mensaje):
        iniciado.set()
        assert continuar.wait(10)
        return enviar(mensaje)

    def bloqueo(*args, **kwargs):
        if args[1] == "aviso.prueba":
            intentos.append(1)
            if len(intentos) == 1:
                raise OperationalError(None, None, Exception(1213, "deadlock simulado"))
        return registrar(*args, **kwargs)

    monkeypatch.setattr(correo, "enviar", lento)
    monkeypatch.setattr(auditoria, "registrar", bloqueo)
    with ThreadPoolExecutor(max_workers=1) as pool:
        solicitud = pool.submit(admin.post, ruta, datos, clave=clave)
        try:
            assert iniciado.wait(10)
            repetida = otro.post(ruta, datos, clave=clave)
            assert repetida.status_code == 409
            assert repetida.get_json()["error"]["code"] == "correo_pendiente"
        finally:
            continuar.set()
        primera = solicitud.result(timeout=10)
    assert primera.status_code == 200, primera.get_json()
    final = otro.post(ruta, datos, clave=clave)
    assert final.headers["Idempotent-Replayed"] == "true"
    assert final.get_json() == primera.get_json()
    assert len(intentos) == 2
    assert len(_correos(app_correo)) == 1


def test_smtp_incierto_no_repite(admin, monkeypatch):
    from app.services import correo

    llamadas = []

    def incierto(mensaje):
        llamadas.append(1)
        raise correo.CorreoNoDisponibleError("Sin confirmación")

    monkeypatch.setattr(correo, "enviar", incierto)
    ruta = "/api/v1/configuracion/correo/prueba"
    datos = {"para": "prueba@example.com"}
    assert admin.post(ruta, datos, clave="incierto-001").status_code == 503
    segunda = admin.post(ruta, datos, clave="incierto-001")
    assert segunda.status_code == 409
    assert segunda.get_json()["error"]["code"] == "correo_pendiente"
    assert llamadas == [1]

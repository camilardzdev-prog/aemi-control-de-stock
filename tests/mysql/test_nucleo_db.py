"""Contra MySQL 8 real: instalación limpia, idempotencia por HTTP, reintento ante
deadlock real, traducción de errores, paginación y `flask stock verificar`.

Los tests se ejecutan en orden sobre una base temporal propia de este módulo.
"""

from __future__ import annotations

import threading
import uuid

import pytest
from sqlalchemy import create_engine, func, select, text

from app import create_app
from app.api.decoradores import idempotente
from app.api.respuestas import paginado, parametro_orden, parametros_paginacion
from app.config import engine_options
from app.errors import ConflictoError, ValidacionError
from app.extensions import db
from app.models import Auditoria
from app.security import passwords
from app.services import auditoria, esquema
from app.services.transacciones import ejecutar_transaccion
from tests.conftest import simular_sesion
from tests.mysql.ayudantes import esperar_bloqueo

pytestmark = pytest.mark.mysql

PASSWORD_ADMIN = "frase de prueba bastante larga 2026"
ADMIN: dict[str, int] = {}  # lo completa test_instalar_sobre_base_vacia
TABLAS_DE_NEGOCIO = (
    "categorias",
    "productos",
    "variantes",
    "proveedores",
    "producto_proveedor",
    "compras",
    "detalle_compras",
    "ventas",
    "detalle_ventas",
    "movimientos_stock",
    "idempotencia",
    "importaciones",
)


@pytest.fixture(scope="module")
def engine_directo(url_base_temporal):
    eng = create_engine(
        url_base_temporal,
        isolation_level="READ COMMITTED",
        connect_args=engine_options()["connect_args"],
    )
    yield eng
    eng.dispose()


@pytest.fixture
def app_mysql(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": url_base_temporal,
            "MIGRACION_URL": url_base_temporal,
            "WTF_CSRF_ENABLED": False,  # CSRF se prueba aparte (tests/integration)
            "RATELIMIT_ENABLED": False,
        }
    )

    # Solo en tests: simula el usuario autenticado a partir de un header.
    simular_sesion(app, header="X-Prueba-Usuario")

    @app.post("/api/v1/_prueba/eco")
    @idempotente("prueba.eco")
    def _eco(payload, session):
        auditoria.registrar(session, "prueba.eco", "prueba", despues=payload)
        session.flush()
        total = session.scalar(
            select(func.count()).select_from(Auditoria).where(Auditoria.accion == "prueba.eco")
        )
        return 201, {"recibido": payload, "registros": total}

    @app.get("/api/v1/_prueba/auditoria")
    def _listar():
        consulta = select(Auditoria).order_by(
            *parametro_orden({"id": Auditoria.id, "fecha": Auditoria.fecha}, "-id")
        )
        return paginado(
            db.session,
            consulta,
            parametros_paginacion(),
            lambda a: {"id": a.id, "accion": a.accion, "fecha": a.fecha},
        )

    yield app
    with app.app_context():
        db.engine.dispose()


def _contar(engine, tabla: str, where: str = "") -> int:
    with engine.connect() as c:
        return c.execute(text(f"SELECT COUNT(*) FROM {tabla} {where}")).scalar()


def _entradas(*, cuit="20-12345678-6", tope="", password=PASSWORD_ADMIN, repetir=None) -> str:
    return (
        "\n".join(
            [
                "Comercio de Prueba",  # negocio
                cuit,
                "",  # moneda (ARS por defecto)
                "",  # símbolo ($)
                "",  # zona horaria (por defecto)
                tope,  # descuento máximo (opcional)
                "Persona Administradora",
                "admin@example.com",
                password,
                repetir if repetir is not None else password,
            ]
        )
        + "\n"
    )


# ------------------------------------------------------------------ instalación
def test_instalar_con_datos_invalidos_no_escribe_nada(app_mysql, engine_directo):
    resultado = app_mysql.test_cli_runner().invoke(
        args=["stock", "instalar"],
        input=_entradas(cuit="20-12345678-9", tope="101", password="corta"),
    )
    assert resultado.exit_code == 1
    assert "negocio_cuit" in resultado.output and "admin_password" in resultado.output
    assert "descuento_maximo: Un porcentaje entre 0 y 100" in resultado.output
    assert _contar(engine_directo, "usuarios") == 0
    assert _contar(engine_directo, "configuracion") == 0
    assert _contar(engine_directo, "auditoria") == 0


def test_instalar_vuelve_a_pedir_solo_lo_incorrecto(app_mysql, engine_directo):
    entrada = _entradas(password="corta") + "una clave larga 1\notra clave larga 2\n"
    resultado = app_mysql.test_cli_runner().invoke(args=["stock", "instalar"], input=entrada)
    assert resultado.output.count("Nombre del negocio:") == 1
    assert "Las contraseñas no coinciden" in resultado.output
    assert resultado.exit_code == 1 and _contar(engine_directo, "usuarios") == 0


def test_instalar_sobre_base_vacia(app_mysql, engine_directo):
    resultado = app_mysql.test_cli_runner().invoke(
        args=["stock", "instalar"], input=_entradas(tope="12,5 %")
    )
    assert resultado.exit_code == 0, resultado.output
    assert "Instalación completada" in resultado.output
    assert PASSWORD_ADMIN not in resultado.output

    with engine_directo.connect() as c:
        usuarios = c.execute(
            text("SELECT id, email, rol, password_hash, activo FROM usuarios")
        ).all()
        config = dict(c.execute(text("SELECT clave, valor FROM configuracion")).all())
        audit = c.execute(text("SELECT accion, usuario_id, datos_despues FROM auditoria")).all()
        secuencias = dict(c.execute(text("SELECT nombre, ultimo_valor FROM secuencias")).all())

    # Un único administrador, con la contraseña en Argon2id
    assert len(usuarios) == 1
    admin = usuarios[0]
    assert (admin.email, admin.rol, admin.activo) == ("admin@example.com", "admin", 1)
    assert admin.password_hash.startswith("$argon2id$")
    assert passwords.verificar(admin.password_hash, PASSWORD_ADMIN)
    # La verificación de permisos no consume AUTO_INCREMENT: el primer admin es el id 1.
    assert admin.id == 1
    ADMIN["id"] = admin.id

    # Solo configuración del negocio
    assert set(config) == {"negocio", "moneda", "regional", "instalacion", "politicas"}
    assert '"20123456786"' in config["negocio"]  # CUIT normalizado
    assert '"ARS"' in config["moneda"]
    assert '"12.50"' in config["politicas"]

    # Una sola auditoría, sin la contraseña
    assert len(audit) == 1 and audit[0].accion == "sistema.instalar"
    assert audit[0].usuario_id == admin.id
    assert PASSWORD_ADMIN not in audit[0].datos_despues
    assert "argon2" not in audit[0].datos_despues

    # Ningún dato de ejemplo
    for tabla in TABLAS_DE_NEGOCIO:
        assert _contar(engine_directo, tabla) == 0, tabla
    assert secuencias == {"venta": 0, "compra": 0, "pedido": 0, "cobro": 0}


def test_instalar_dos_veces_no_modifica_nada(app_mysql, engine_directo):
    antes = (_contar(engine_directo, "usuarios"), _contar(engine_directo, "configuracion"))
    resultado = app_mysql.test_cli_runner().invoke(args=["stock", "instalar"], input=_entradas())
    assert resultado.exit_code == 1
    assert "ya está instalado" in resultado.output
    assert (_contar(engine_directo, "usuarios"), _contar(engine_directo, "configuracion")) == antes


def test_verificar_controla_tablas_triggers_y_respaldo(
    app_mysql, engine_directo, tmp_path, monkeypatch
):
    monkeypatch.setattr(app_mysql, "instance_path", str(tmp_path))
    correr = app_mysql.test_cli_runner().invoke
    salida = correr(args=["stock", "verificar"]).output
    assert "[OK] tablas" in salida and "[OK] triggers" in salida, salida
    assert "no hay respaldos" in salida

    # La cuenta de la aplicación no ve triggers y no hay otra con qué mirarlos: no es un OK.
    monkeypatch.setattr(esquema, "triggers_visibles", lambda conexion: {})
    monkeypatch.delenv("DB_BACKUP_USER", raising=False)
    salida = correr(args=["stock", "verificar"]).output
    assert "[SIN VERIFICAR] triggers" in salida, salida
    monkeypatch.undo()
    monkeypatch.setattr(app_mysql, "instance_path", str(tmp_path))

    (tmp_path / "backups").mkdir()
    roto = tmp_path / "backups" / "stock-roto.sql"
    roto.write_text("CREATE TABLE `ventas` ();\n")
    with engine_directo.connect() as c:
        definicion = c.execute(text("SHOW CREATE TRIGGER trg_ventas_bd")).one()[2]
    with engine_directo.begin() as c:
        c.execute(text("DROP TRIGGER trg_ventas_bd"))
    try:
        resultado = correr(args=["stock", "verificar"])
    finally:
        with engine_directo.begin() as c:
            c.exec_driver_sql(definicion.replace("%", "%%"))
    assert "[FALLA] triggers: falta trg_ventas_bd" in resultado.output, resultado.output
    assert "[FALLA] ultimo_respaldo: stock-roto.sql" in resultado.output
    assert resultado.exit_code == 1
    assert "[OK] triggers" in correr(args=["stock", "verificar"]).output

    resultado = correr(args=["stock", "verificar-respaldo", str(roto)])
    assert resultado.exit_code == 1 and "NO utilizable" in resultado.output


def test_verificar_detecta_estado_y_privilegios(app_mysql):
    resultado = app_mysql.test_cli_runner().invoke(args=["stock", "verificar"])
    salida = resultado.output
    # permisos_app: el comodín de la cuenta de pruebas cubre todas las tablas de grants_app.
    for chequeo in ("conexion", "esquema", "instalacion", "conciliacion_stock", "permisos_app"):
        assert f"[OK] {chequeo}" in salida, salida
    # La cuenta de pruebas tiene ALL PRIVILEGES sobre su base: debe señalarse como exceso.
    assert "[FALLA] privilegios_app" in salida and "privilegios amplios" in salida
    assert resultado.exit_code == 1


# ------------------------------------------------------------------ idempotencia por HTTP
def _post(cliente, cuerpo, clave, usuario="admin"):
    if usuario == "admin":
        usuario = str(ADMIN["id"])
    headers = {"X-Prueba-Usuario": usuario} if usuario else {}
    if clave:
        headers["Idempotency-Key"] = clave
    return cliente.post("/api/v1/_prueba/eco", json=cuerpo, headers=headers)


def test_escritura_sin_usuario_es_401(app_mysql):
    resp = _post(app_mysql.test_client(), {"x": 1}, str(uuid.uuid4()), usuario=None)
    assert resp.status_code == 401


def test_escritura_sin_clave_es_422(app_mysql):
    resp = _post(app_mysql.test_client(), {"x": 1}, None)
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "clave_idempotencia_invalida"


def test_misma_clave_mismo_payload_no_duplica(app_mysql, engine_directo):
    cliente = app_mysql.test_client()
    clave = str(uuid.uuid4())
    filtro = "WHERE accion = 'prueba.eco'"
    antes = _contar(engine_directo, "auditoria", filtro)

    r1 = _post(cliente, {"producto": "A", "cantidad": 2}, clave)
    r2 = _post(cliente, {"cantidad": 2, "producto": "A"}, clave)  # mismo contenido, otro orden

    assert r1.status_code == r2.status_code == 201
    assert "Idempotent-Replayed" not in r1.headers
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert r1.get_json() == r2.get_json()
    assert _contar(engine_directo, "auditoria", filtro) == antes + 1
    assert _contar(engine_directo, "idempotencia", f"WHERE clave = '{clave}'") == 1


def test_misma_clave_otro_payload_es_409(app_mysql, engine_directo):
    cliente = app_mysql.test_client()
    clave = str(uuid.uuid4())
    assert _post(cliente, {"cantidad": 1}, clave).status_code == 201
    antes = _contar(engine_directo, "auditoria")

    r = _post(cliente, {"cantidad": 999}, clave)
    assert r.status_code == 409
    assert r.get_json()["error"]["code"] == "clave_idempotencia_reutilizada"
    assert _contar(engine_directo, "auditoria") == antes


def test_misma_clave_de_otro_usuario_es_409(app_mysql, engine_directo):
    with engine_directo.begin() as c:
        c.execute(
            text(
                "INSERT INTO usuarios (nombre, email, password_hash, rol) "
                "VALUES ('Empleado prueba', 'empleado@example.com', 'x', 'empleado')"
            )
        )
        otro = c.execute(
            text("SELECT id FROM usuarios WHERE email='empleado@example.com'")
        ).scalar()
    cliente = app_mysql.test_client()
    clave = str(uuid.uuid4())
    assert _post(cliente, {"a": 1}, clave).status_code == 201
    r = _post(cliente, {"a": 1}, clave, usuario=str(otro))
    assert r.status_code == 409  # no se filtra la respuesta guardada de otro usuario


def test_pedidos_simultaneos_con_la_misma_clave(app_mysql, engine_directo):
    clave = str(uuid.uuid4())
    filtro = "WHERE accion = 'prueba.eco'"
    antes = _contar(engine_directo, "auditoria", filtro)
    respuestas = []

    def enviar():
        respuestas.append(_post(app_mysql.test_client(), {"simultaneo": True}, clave))

    hilos = [threading.Thread(target=enviar) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)

    assert [r.status_code for r in respuestas] == [201] * 4
    assert sum(1 for r in respuestas if r.headers.get("Idempotent-Replayed")) == 3
    assert _contar(engine_directo, "auditoria", filtro) == antes + 1


# ------------------------------------------------------------------ transacciones reales
def test_reintento_ante_deadlock_real(app_mysql, engine_directo):
    """Provoca un deadlock genuino en InnoDB y verifica que la operación se reintenta."""
    intentos: list[int] = []
    tomo_primer_bloqueo = threading.Event()
    resultado: dict = {}

    def operacion(session):
        intentos.append(1)
        session.execute(
            text("SELECT ultimo_valor FROM secuencias WHERE nombre='compra' FOR UPDATE")
        )
        tomo_primer_bloqueo.set()
        session.execute(text("SELECT ultimo_valor FROM secuencias WHERE nombre='venta' FOR UPDATE"))
        return len(intentos)

    # Transacción A: "pesada" (InnoDB elige como víctima a la más liviana) y toma 'venta'.
    con_a = engine_directo.connect()
    tx_a = con_a.begin()
    for _ in range(50):
        con_a.execute(
            text("INSERT INTO auditoria (accion, entidad) VALUES ('prueba.peso', 'prueba')")
        )
    con_a.execute(text("SELECT ultimo_valor FROM secuencias WHERE nombre='venta' FOR UPDATE"))

    def en_hilo():
        with app_mysql.app_context():
            try:
                resultado["valor"] = ejecutar_transaccion(operacion, dormir=lambda s: None)
            except Exception as exc:  # pragma: no cover - diagnóstico
                resultado["error"] = repr(exc)

    hilo = threading.Thread(target=en_hilo)
    hilo.start()
    assert tomo_primer_bloqueo.wait(10)
    esperar_bloqueo(con_a)  # la operación queda esperando 'venta'
    # A pide 'compra' -> ciclo de espera -> deadlock: InnoDB aborta la operación.
    con_a.execute(text("SELECT ultimo_valor FROM secuencias WHERE nombre='compra' FOR UPDATE"))
    tx_a.rollback()
    con_a.close()
    hilo.join(timeout=30)

    assert "error" not in resultado, resultado.get("error")
    assert resultado["valor"] == 2 and len(intentos) == 2
    assert _contar(engine_directo, "auditoria", "WHERE accion = 'prueba.peso'") == 0


def test_errores_reales_se_traducen_y_revierten(app_mysql, engine_directo):
    with app_mysql.app_context():

        def variante_con_stock(session):
            session.execute(text("INSERT INTO productos (nombre) VALUES ('Temporal')"))
            session.execute(
                text(
                    "INSERT INTO variantes (producto_id, sku, precio_compra, precio_venta, stock_actual) "
                    "VALUES (LAST_INSERT_ID(), 'TMP-1', 1, 1, 5)"
                )
            )

        with pytest.raises(ConflictoError) as exc:
            ejecutar_transaccion(variante_con_stock)
        assert exc.value.code == "stock_sin_movimiento"

        with pytest.raises(ValidacionError) as exc:
            ejecutar_transaccion(
                lambda s: s.execute(
                    text("INSERT INTO proveedores (nombre_comercial, cuit) VALUES ('P', 'abc')")
                )
            )
        assert exc.value.details["restriccion"] == "ck_proveedores_cuit_formato"

        def categoria_duplicada(session):
            session.execute(text("INSERT INTO categorias (nombre) VALUES ('Dup')"))
            session.execute(text("INSERT INTO categorias (nombre) VALUES ('Dup')"))

        with pytest.raises(ConflictoError) as exc:
            ejecutar_transaccion(categoria_duplicada)
        assert exc.value.code == "duplicado"

    # Todo se revirtió: la base sigue sin datos de negocio.
    for tabla in ("productos", "variantes", "proveedores", "categorias"):
        assert _contar(engine_directo, tabla) == 0, tabla


# ------------------------------------------------------------------ paginación
def test_paginacion_sobre_datos_reales(app_mysql, engine_directo):
    cliente = app_mysql.test_client()
    cliente.environ_base["HTTP_X_PRUEBA_USUARIO"] = str(ADMIN["id"])
    total = _contar(engine_directo, "auditoria")
    r = cliente.get("/api/v1/_prueba/auditoria?pagina=1&por_pagina=2&orden=-id")
    cuerpo = r.get_json()
    assert r.status_code == 200
    assert cuerpo["meta"] == {
        "pagina": 1,
        "por_pagina": 2,
        "total": total,
        "paginas": -(-total // 2),
    }
    ids = [f["id"] for f in cuerpo["data"]]
    assert ids == sorted(ids, reverse=True) and len(ids) == 2
    assert cuerpo["data"][0]["fecha"].endswith("Z")

    assert cliente.get("/api/v1/_prueba/auditoria?por_pagina=500").status_code == 422
    assert cliente.get("/api/v1/_prueba/auditoria?orden=password_hash").status_code == 422

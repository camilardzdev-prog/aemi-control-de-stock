"""Contra MySQL 8 real: login con CSRF real, bloqueo, revocación de sesiones,
roles y administración de usuarios. Base temporal propia de este módulo."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text

from app import create_app
from app.config import engine_options
from app.errors import ConflictoError
from app.extensions import db, limiter
from app.security import dispositivos
from app.services import instalacion, usuarios
from app.services.transacciones import ejecutar_transaccion
from tests.mysql.ayudantes import Navegador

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


def _crear_app(url, **extra):
    return create_app({"SQLALCHEMY_DATABASE_URI": url, "RATELIMIT_ENABLED": False, **extra})


@pytest.fixture
def app_auth(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = _crear_app(url_base_temporal)  # CSRF HABILITADO: se prueba el flujo real
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    """Admin (vía instalación real) y un empleado. Datos de prueba en la base temporal."""
    import os
    import secrets as _s

    os.environ.setdefault("SECRET_KEY", _s.token_urlsafe(48))
    previo = os.environ.get("APP_ENV")
    os.environ["APP_ENV"] = "testing"
    app = _crear_app(url_base_temporal)
    with app.app_context():
        admin = ejecutar_transaccion(
            lambda s: instalacion.instalar(
                s,
                instalacion.DatosInstalacion(
                    negocio_nombre="Comercio de Prueba",
                    admin_nombre="Admin Prueba",
                    admin_email="admin@example.com",
                    admin_password=PWD_ADMIN,
                    zona_horaria="America/Argentina/Buenos_Aires",
                ),
                version="test",
            )
        )
        empleado = ejecutar_transaccion(
            lambda s: usuarios.crear(
                s,
                {
                    "nombre": "Empleado Prueba",
                    "email": "empleado@example.com",
                    "rol": "empleado",
                    "password": PWD_EMPLEADO,
                },
                actor_id=admin.id,
            )
        )
        ids = {"admin": admin.id, "empleado": empleado.id}
        db.engine.dispose()
    if previo is None:
        os.environ.pop("APP_ENV", None)
    else:
        os.environ["APP_ENV"] = previo
    return ids


def _err(resp):
    return resp.get_json()["error"]


# ------------------------------------------------------------------ login
def test_login_correcto_y_sesion(app_auth, cuentas, engine_directo):
    nav = Navegador(app_auth)
    r = nav.login("ADMIN@example.com ", PWD_ADMIN)  # email sin distinguir mayúsculas/espacios
    assert r.status_code == 200
    datos = r.get_json()["data"]
    assert datos["rol"] == "admin" and "usuarios.administrar" in datos["permisos"]
    assert "password_hash" not in datos and "version_sesion" not in datos

    sesion = nav.get("/api/v1/auth/sesion")
    assert sesion.status_code == 200 and sesion.get_json()["data"]["email"] == "admin@example.com"
    cookie = sesion.headers.get("Set-Cookie", "") + r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie

    pagina = nav.get("/")
    assert pagina.status_code == 200 and "Admin Prueba" in pagina.get_data(as_text=True)


def test_login_sin_csrf_es_rechazado(app_auth, cuentas):
    r = app_auth.test_client().post(
        "/api/v1/auth/login", json={"email": "admin@example.com", "password": PWD_ADMIN}
    )
    assert r.status_code == 400 and _err(r)["code"] == "csrf_invalido"


def test_error_de_login_no_revela_si_el_email_existe(app_auth, cuentas, engine_directo):
    r1 = Navegador(app_auth).login("admin@example.com", "incorrecta-123456")
    r2 = Navegador(app_auth).login("noexiste@example.com", "incorrecta-123456")
    assert r1.status_code == r2.status_code == 401
    e1, e2 = _err(r1), _err(r2)
    assert (
        (e1["code"], e1["message"])
        == (e2["code"], e2["message"])
        == (
            "credenciales_invalidas",
            "Email o contraseña incorrectos.",
        )
    )
    with engine_directo.begin() as c:  # deja el contador limpio para el resto de los tests
        c.execute(
            text("UPDATE usuarios SET intentos_fallidos = 0 WHERE email = 'admin@example.com'")
        )


def test_bloqueo_temporal_tras_intentos_fallidos(app_auth, cuentas, engine_directo):
    for _ in range(5):
        assert (
            Navegador(app_auth).login("empleado@example.com", "mal-mal-mal-123").status_code == 401
        )
    # Bloqueada: ni siquiera la contraseña correcta entra
    r = Navegador(app_auth).login("empleado@example.com", PWD_EMPLEADO)
    assert r.status_code == 429 and _err(r)["code"] == "demasiados_intentos"
    with engine_directo.connect() as c:
        bloqueo = c.execute(
            text("SELECT COUNT(*) FROM auditoria WHERE accion = 'sesion.bloqueo_temporal'")
        ).scalar()
    assert bloqueo == 1
    # Vence el bloqueo -> vuelve a entrar
    with engine_directo.begin() as c:
        c.execute(
            text(
                "UPDATE usuarios SET bloqueado_hasta = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE "
                "WHERE email = 'empleado@example.com'"
            )
        )
    assert Navegador(app_auth).login("empleado@example.com", PWD_EMPLEADO).status_code == 200


def test_limite_por_email_es_uniforme(
    url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas
):
    """El límite por email aplica igual a cuentas inexistentes (no revela cuáles existen)."""
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = create_app({"SQLALCHEMY_DATABASE_URI": url_base_temporal, "RATELIMIT_ENABLED": True})
    codigos = [
        Navegador(app).login("fantasma@example.com", "x-x-x-x-x-x").status_code for _ in range(6)
    ]
    assert codigos == [401] * 5 + [429]
    with app.app_context():
        db.engine.dispose()


# ------------------------------------------------------------------ dispositivos conocidos
@pytest.fixture
def app_limitada(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    """Con los límites activos. Cada prueba arranca y termina con las cuentas sin bloquear."""
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = _crear_app(url_base_temporal, RATELIMIT_ENABLED=True)

    def limpiar():
        with app.app_context():
            limiter.reset()
            db.session.execute(
                text("UPDATE usuarios SET intentos_fallidos = 0, bloqueado_hasta = NULL")
            )
            db.session.commit()

    limpiar()
    yield app
    limpiar()
    with app.app_context():
        db.engine.dispose()


def _intentos(nav, email, cantidad, ip="203.0.113.9"):
    nav.c.environ_base["REMOTE_ADDR"] = ip
    return [nav.login(email, "mal-mal-mal-123").status_code for _ in range(cantidad)]


def test_un_tercero_no_deja_afuera_a_quien_ya_ingreso(app_limitada):
    propia = Navegador(app_limitada)
    assert propia.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    assert propia.post("/api/v1/auth/logout", {}, idempotente=False).status_code == 200

    assert _intentos(Navegador(app_limitada), "empleado@example.com", 6) == [401] * 5 + [429]
    # Desde la misma conexión, además, agota el límite por IP con otros emails
    otro = Navegador(app_limitada)
    otro.abrir_login()
    for n in range(30):
        otro.login(f"nadie{n}@example.com", "mal-mal-mal-123")

    propia.token = None
    assert propia.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    # Entrar no levanta el bloqueo: el tercero no recupera intentos
    assert _intentos(Navegador(app_limitada), "empleado@example.com", 1, "198.51.100.7") == [429]
    r = Navegador(app_limitada).login("empleado@example.com", PWD_EMPLEADO)
    assert r.status_code == 429  # un navegador nuevo sí espera: es el límite conocido


def test_cambiar_de_ip_no_da_mas_intentos(app_limitada):
    codigos = []
    for n in range(8):
        codigos += _intentos(Navegador(app_limitada), "admin@example.com", 1, f"203.0.113.{n}")
    assert codigos == [401] * 5 + [429] * 3


def test_un_dispositivo_conocido_tambien_tiene_limite(app_limitada):
    nav = Navegador(app_limitada)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    nav.post("/api/v1/auth/logout", {}, idempotente=False)
    nav.token = None
    assert _intentos(nav, "empleado@example.com", 6) == [401] * 5 + [429]
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 429
    # Sus errores no bloquean la cuenta para los demás
    assert Navegador(app_limitada).login("empleado@example.com", PWD_EMPLEADO).status_code == 200


def test_la_cookie_del_dispositivo_vale_para_una_sola_cuenta(app_limitada):
    nav = Navegador(app_limitada)
    r = nav.login("empleado@example.com", PWD_EMPLEADO)
    galleta = next(c for c in r.headers.getlist("Set-Cookie") if c.startswith("aemi_dispositivo_"))
    assert "HttpOnly" in galleta and "SameSite=Strict" in galleta
    assert "Path=/api/v1/auth/login" in galleta and "empleado" not in galleta

    ruta = {"path": "/api/v1/auth/login"}
    nombre, valor = galleta.split(";")[0].split("=", 1)
    with app_limitada.test_request_context():
        ajena = dispositivos._cookie(dispositivos._huella("admin@example.com"))
    _intentos(Navegador(app_limitada), "admin@example.com", 5)
    _intentos(Navegador(app_limitada), "empleado@example.com", 5)
    for cookie, contenido, email, clave in (
        (ajena, valor, "admin@example.com", PWD_ADMIN),  # copiada a otra cuenta
        (nombre, valor[:-2] + "xx", "empleado@example.com", PWD_EMPLEADO),  # alterada
    ):
        intruso = Navegador(app_limitada)
        intruso.c.set_cookie(cookie, contenido, **ruta)
        assert intruso.login(email, clave).status_code == 429


# ------------------------------------------------------------------ revocación de sesiones
def test_cambio_de_password_cierra_las_otras_sesiones(app_auth, cuentas):
    a, b = Navegador(app_auth), Navegador(app_auth)
    assert a.login("admin@example.com", PWD_ADMIN).status_code == 200
    assert b.login("admin@example.com", PWD_ADMIN).status_code == 200

    nueva = "otra frase larga del responsable 99"
    r = b.post(
        "/api/v1/auth/cambiar-password", {"actual": PWD_ADMIN, "nueva": nueva}, idempotente=False
    )
    assert r.status_code == 200
    b.token = r.get_json()["csrf_token"]

    assert a.get("/api/v1/auth/sesion").status_code == 401  # sesión vieja revocada
    assert b.get("/api/v1/auth/sesion").status_code == 200  # este dispositivo sigue

    # Se restaura la contraseña original para el resto del módulo
    r = b.post(
        "/api/v1/auth/cambiar-password", {"actual": nueva, "nueva": PWD_ADMIN}, idempotente=False
    )
    assert r.status_code == 200


def test_cambio_de_password_valida_actual_y_politica(app_auth, cuentas):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    r = nav.post(
        "/api/v1/auth/cambiar-password",
        {"actual": "equivocada", "nueva": "otra clave larga 123"},
        idempotente=False,
    )
    assert r.status_code == 422 and "actual" in _err(r)["details"]["campos"]
    r = nav.post(
        "/api/v1/auth/cambiar-password", {"actual": PWD_ADMIN, "nueva": "corta"}, idempotente=False
    )
    assert r.status_code == 422 and "nueva" in _err(r)["details"]["campos"]


def test_logout_revoca_copias_de_la_cookie(app_auth, cuentas):
    original = Navegador(app_auth)
    original.login("admin@example.com", PWD_ADMIN)
    cookie = original.c.get_cookie("aemicode_stock_sesion")
    copia = app_auth.test_client()
    copia.set_cookie("aemicode_stock_sesion", cookie.value)
    assert copia.get("/api/v1/auth/sesion").status_code == 200  # la copia funcionaba

    assert original.post("/api/v1/auth/logout", {}, idempotente=False).status_code == 200
    assert copia.get("/api/v1/auth/sesion").status_code == 401  # y deja de funcionar
    assert original.get("/api/v1/auth/sesion").status_code == 401


def test_duracion_maxima_de_sesion(app_auth, cuentas):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    with nav.c.session_transaction() as sesion:
        sesion["inicio"] = 0  # sesión iniciada hace "mucho"
    assert nav.get("/api/v1/auth/sesion").status_code == 401


# ------------------------------------------------------------------ roles
@pytest.mark.parametrize(
    ("metodo", "url", "cuerpo"),
    [
        ("get", "/api/v1/usuarios", None),
        ("get", "/api/v1/usuarios/1", None),
        (
            "post",
            "/api/v1/usuarios",
            {
                "nombre": "X",
                "email": "x@example.com",
                "rol": "admin",
                "password": "una clave muy larga 1",
            },
        ),
        ("patch", "/api/v1/usuarios/1", {"activo": False}),
        ("post", "/api/v1/usuarios/1/password", {"password": "una clave muy larga 1"}),
    ],
)
def test_empleado_no_administra_usuarios(app_auth, cuentas, engine_directo, metodo, url, cuerpo):
    nav = Navegador(app_auth)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    antes = _contar_usuarios(engine_directo)
    r = nav.get(url) if metodo == "get" else getattr(nav, metodo)(url, cuerpo)
    assert r.status_code == 403 and _err(r)["code"] == "permiso_denegado"
    assert _contar_usuarios(engine_directo) == antes


def _contar_usuarios(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT COUNT(*), SUM(activo) FROM usuarios")).one()


def test_sesion_del_empleado_no_incluye_costos(app_auth, cuentas):
    nav = Navegador(app_auth)
    datos = nav.login("empleado@example.com", PWD_EMPLEADO).get_json()["data"]
    assert "productos.ver" in datos["permisos"]
    assert "productos.ver_costos" not in datos["permisos"]


# ------------------------------------------------------------------ administración de usuarios
def test_admin_crea_usuario_de_forma_idempotente(app_auth, cuentas, engine_directo):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    clave = str(uuid.uuid4())
    cuerpo = {
        "nombre": "Vendedora",
        "email": "vendedora@example.com",
        "rol": "empleado",
        "password": "mostrador seguro clave 2026",
    }
    r1 = nav.post("/api/v1/usuarios", cuerpo, clave=clave)
    r2 = nav.post("/api/v1/usuarios", cuerpo, clave=clave)
    assert r1.status_code == r2.status_code == 201
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert "password" not in r1.get_json()["data"] and "password_hash" not in r1.get_json()["data"]
    with engine_directo.connect() as c:
        assert (
            c.execute(
                text("SELECT COUNT(*) FROM usuarios WHERE email='vendedora@example.com'")
            ).scalar()
            == 1
        )
        # Ninguna contraseña en texto plano en auditoría ni en las respuestas guardadas
        auditoria = " ".join(
            str(f[0]) for f in c.execute(text("SELECT datos_despues FROM auditoria"))
        )
        guardadas = " ".join(
            str(f[0]) for f in c.execute(text("SELECT respuesta FROM idempotencia"))
        )
    assert "mostrador seguro clave 2026" not in auditoria + guardadas
    assert "$argon2" not in auditoria + guardadas


def test_admin_validaciones_de_alta(app_auth, cuentas):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    base = {
        "nombre": "Otro",
        "email": "admin@example.com",
        "rol": "empleado",
        "password": "una clave larga 2026",
    }
    assert _err(nav.post("/api/v1/usuarios", base))["code"] == "email_en_uso"
    r = nav.post("/api/v1/usuarios", {**base, "email": "nuevo@example.com", "password": "corta"})
    assert r.status_code == 422 and "password" in _err(r)["details"]["campos"]
    r = nav.post("/api/v1/usuarios", {**base, "email": "nuevo@example.com", "rol": "superusuario"})
    assert r.status_code == 422 and "rol" in _err(r)["details"]["campos"]
    r = nav.post("/api/v1/usuarios", {**base, "email": "nuevo@example.com", "password_hash": "x"})
    assert (
        r.status_code == 422 and "password_hash" in _err(r)["details"]["campos"]
    )  # campo no permitido


def test_admin_no_puede_degradarse_a_si_mismo(app_auth, cuentas):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    for cambio in ({"rol": "empleado"}, {"activo": False}):
        r = nav.patch(f"/api/v1/usuarios/{cuentas['admin']}", cambio)
        assert r.status_code == 409 and _err(r)["code"] == "auto_degradacion"


def test_nunca_queda_sin_administrador(app_auth, cuentas):
    with app_auth.app_context(), pytest.raises(ConflictoError) as exc:
        ejecutar_transaccion(
            lambda s: usuarios.actualizar(s, cuentas["admin"], {"activo": False}, actor_id=-1)
        )
    assert exc.value.code == "ultimo_administrador"


def test_desactivar_empleado_cierra_su_sesion(app_auth, cuentas, engine_directo):
    admin, empleado = Navegador(app_auth), Navegador(app_auth)
    admin.login("admin@example.com", PWD_ADMIN)
    assert empleado.login("empleado@example.com", PWD_EMPLEADO).status_code == 200

    r = admin.patch(f"/api/v1/usuarios/{cuentas['empleado']}", {"activo": False})
    assert r.status_code == 200 and r.get_json()["data"]["activo"] is False
    assert empleado.get("/api/v1/auth/sesion").status_code == 401
    assert Navegador(app_auth).login("empleado@example.com", PWD_EMPLEADO).status_code == 401

    assert (
        admin.patch(f"/api/v1/usuarios/{cuentas['empleado']}", {"activo": True}).status_code == 200
    )
    with engine_directo.connect() as c:
        acciones = [
            f[0]
            for f in c.execute(
                text("SELECT datos_antes FROM auditoria WHERE accion='usuario.actualizar'")
            )
        ]
    assert acciones  # cada cambio queda auditado con el estado anterior


def test_restablecer_password_revoca_y_desbloquea(app_auth, cuentas, engine_directo):
    admin, empleado = Navegador(app_auth), Navegador(app_auth)
    admin.login("admin@example.com", PWD_ADMIN)
    empleado.login("empleado@example.com", PWD_EMPLEADO)
    with engine_directo.begin() as c:
        c.execute(
            text("UPDATE usuarios SET intentos_fallidos = 3 WHERE email='empleado@example.com'")
        )

    nueva = "clave restablecida por admin 1"
    r = admin.post(f"/api/v1/usuarios/{cuentas['empleado']}/password", {"password": nueva})
    assert r.status_code == 200
    assert empleado.get("/api/v1/auth/sesion").status_code == 401
    assert Navegador(app_auth).login("empleado@example.com", nueva).status_code == 200
    with engine_directo.connect() as c:
        assert (
            c.execute(
                text("SELECT intentos_fallidos FROM usuarios WHERE email='empleado@example.com'")
            ).scalar()
            == 0
        )
    # Se restaura para el resto del módulo
    admin.post(f"/api/v1/usuarios/{cuentas['empleado']}/password", {"password": PWD_EMPLEADO})


def test_listado_de_usuarios_paginado_y_filtrado(app_auth, cuentas):
    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    r = nav.get("/api/v1/usuarios?rol=empleado&orden=email&por_pagina=10")
    assert r.status_code == 200
    cuerpo = r.get_json()
    assert all(u["rol"] == "empleado" for u in cuerpo["data"])
    assert cuerpo["meta"]["total"] == len(cuerpo["data"])
    assert all("password_hash" not in u for u in cuerpo["data"])
    assert nav.get("/api/v1/usuarios?orden=password_hash").status_code == 422


# ------------------------------------------------------------------ páginas
def test_login_redirige_si_ya_hay_sesion_y_evita_redireccion_abierta(app_auth, cuentas):
    anonimo = app_auth.test_client()
    for destino in (
        "//sitio-externo.example",
        "/%09/sitio-externo.example",
        "/%0A/sitio-externo.example",
        "/%5Csitio-externo.example",
        "https://sitio-externo.example",
    ):
        html = anonimo.get(f"/login?siguiente={destino}").get_data(as_text=True)
        assert 'data-siguiente="/"' in html, destino
    html = anonimo.get("/login?siguiente=/ventas").get_data(as_text=True)
    assert 'data-siguiente="/ventas"' in html

    nav = Navegador(app_auth)
    nav.login("admin@example.com", PWD_ADMIN)
    r = nav.get("/login")
    assert r.status_code == 302 and r.headers["Location"] == "/"


# ------------------------------------------------------------------ páginas del panel por rol
@pytest.mark.parametrize(
    ("ruta", "admin_ok", "empleado_ok"),
    [
        ("/", True, True),
        ("/productos", True, True),
        ("/ventas", True, True),
        ("/movimientos", True, True),
        ("/conteo", True, False),
        ("/informes", True, False),
        ("/auditoria", True, False),
        ("/configuracion", True, False),
    ],
)
def test_paginas_del_panel_segun_rol(app_auth, cuentas, ruta, admin_ok, empleado_ok):
    for email, pwd, esperado in (
        ("admin@example.com", PWD_ADMIN, admin_ok),
        ("empleado@example.com", PWD_EMPLEADO, empleado_ok),
    ):
        nav = Navegador(app_auth)
        assert nav.login(email, pwd).status_code == 200
        r = nav.get(ruta)
        assert r.status_code == (200 if esperado else 403), (email, ruta, r.status_code)
        if esperado:
            html = r.get_data(as_text=True)
            assert ('href="/configuracion"' in html) == (email.startswith("admin"))  # menú por rol


# ------------------------------------------------------------------ límites y cuentas desactivadas
def test_cambio_de_password_limita_los_intentos(
    url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas
):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = create_app({"SQLALCHEMY_DATABASE_URI": url_base_temporal, "RATELIMIT_ENABLED": True})
    nav = Navegador(app)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    cuerpo = {"actual": "no es la contraseña", "nueva": "otra frase larga y segura 2026"}
    estados = [
        nav.post("/api/v1/auth/cambiar-password", cuerpo, idempotente=False).status_code
        for _ in range(11)
    ]
    assert 429 not in estados[:10] and estados[10] == 429
    with app.app_context():
        db.engine.dispose()


def test_cuenta_desactivada_verifica_la_password_igual(app_auth, cuentas, monkeypatch):
    from app.security import passwords

    verificadas = []
    real = passwords.verificar
    monkeypatch.setattr(passwords, "verificar", lambda h, p: verificadas.append(h) or real(h, p))
    with app_auth.app_context():
        db.session.execute(
            text("UPDATE usuarios SET activo = 0 WHERE email = 'empleado@example.com'")
        )
        db.session.commit()
    try:
        r = Navegador(app_auth).login("empleado@example.com", "cualquiera")
        assert r.status_code == 401 and len(verificadas) == 1
    finally:
        with app_auth.app_context():
            db.session.execute(text("UPDATE usuarios SET activo = 1"))
            db.session.commit()

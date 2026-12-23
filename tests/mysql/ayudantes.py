"""Ayudantes para tests contra MySQL real."""

from __future__ import annotations

import re
import time
import uuid

from sqlalchemy import text


class Navegador:
    """Cliente que se comporta como el frontend: toma el CSRF de la página y lo envía."""

    def __init__(self, app):
        self.c = app.test_client()
        self.token = None

    def abrir_login(self):
        html = self.c.get("/login").get_data(as_text=True)
        self.token = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)

    def login(self, email, password):
        if self.token is None:
            self.abrir_login()
        r = self.post(
            "/api/v1/auth/login", {"email": email, "password": password}, idempotente=False
        )
        if r.status_code == 200:
            self.token = r.get_json()["csrf_token"]
        return r

    def _headers(self, idempotente, clave):
        h = {"X-CSRFToken": self.token or ""}
        if idempotente:
            h["Idempotency-Key"] = clave or str(uuid.uuid4())
        return h

    def get(self, url):
        return self.c.get(url)

    def post(self, url, cuerpo, *, idempotente=True, clave=None):
        return self.c.post(url, json=cuerpo, headers=self._headers(idempotente, clave))

    def put(self, url, cuerpo, *, clave=None):
        return self.c.put(url, json=cuerpo, headers=self._headers(True, clave))

    def patch(self, url, cuerpo, *, clave=None):
        return self.c.patch(url, json=cuerpo, headers=self._headers(True, clave))

    def delete(self, url):
        return self.c.delete(url, headers=self._headers(False, None))

    def subir(self, url, campos):
        return self.c.post(
            url, data=campos, headers=self._headers(False, None), content_type="multipart/form-data"
        )


def crear_app(url, **extra):
    from app import create_app

    return create_app({"SQLALCHEMY_DATABASE_URI": url, "RATELIMIT_ENABLED": False, **extra})


def preparar_cuentas(url, *, password_admin: str, password_empleado: str) -> dict[str, int]:
    """Instala (admin real vía `instalar`) y crea un empleado en la base temporal de pruebas."""
    import os
    import secrets

    from app.extensions import db
    from app.services import instalacion, usuarios
    from app.services.transacciones import ejecutar_transaccion

    anterior = {k: os.environ.get(k) for k in ("APP_ENV", "SECRET_KEY")}
    os.environ["APP_ENV"] = "testing"
    os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(48))
    try:
        app = crear_app(url)
        with app.app_context():
            admin = ejecutar_transaccion(
                lambda s: instalacion.instalar(
                    s,
                    instalacion.DatosInstalacion(
                        negocio_nombre="Comercio de Prueba",
                        admin_nombre="Responsable Prueba",
                        admin_email="admin@example.com",
                        admin_password=password_admin,
                        zona_horaria="America/Argentina/Buenos_Aires",
                    ),
                    version="test",
                )
            )
            empleado = ejecutar_transaccion(
                lambda s: usuarios.crear(
                    s,
                    {
                        "nombre": "Cajero Prueba",
                        "email": "empleado@example.com",
                        "rol": "empleado",
                        "password": password_empleado,
                    },
                    actor_id=admin.id,
                )
            )
            ids = {"admin": admin.id, "empleado": empleado.id}
            db.engine.dispose()
        return ids
    finally:
        for k, v in anterior.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def esperar_bloqueo(
    conexion, cantidad: int = 1, *, listo=lambda: False, limite: float = 20
) -> None:
    """Espera a que otras ``cantidad`` conexiones de esta base queden trabadas en un bloqueo.

    Una consulta se da por trabada si sigue en curso, sin cambios, durante varias lecturas
    seguidas. ``listo`` permite terminar antes si ya no hay nada que esperar.
    """
    consulta = text(
        "SELECT ID, INFO FROM information_schema.PROCESSLIST "
        "WHERE DB = DATABASE() AND COMMAND = 'Query' AND ID <> CONNECTION_ID()"
    )
    repetidas: dict[tuple, int] = {}
    vence = time.monotonic() + limite
    while time.monotonic() < vence:
        if listo():
            return
        en_curso = [tuple(f) for f in conexion.execute(consulta)]
        repetidas = {f: repetidas.get(f, 0) + 1 for f in en_curso}
        if sum(veces >= 5 for veces in repetidas.values()) >= cantidad:
            return
        time.sleep(0.03)
    raise AssertionError(f"No hubo {cantidad} conexiones esperando un bloqueo: {en_curso}")

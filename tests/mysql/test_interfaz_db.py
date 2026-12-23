"""Interfaz en un navegador real (Edge): ver tests/js/interfaz.e2e.mjs.

Se omite en las mismas condiciones que test_navegador_db.py. Está en su propio módulo para
tener su propia base temporal.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading

from werkzeug.serving import make_server

from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas
from tests.mysql.test_navegador_db import PWD, RAIZ, pytestmark  # noqa: F401


def test_graficos_celular_y_desbordes(
    url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte
):
    """Gráficos interactivos, navegación del celular por rol y ausencia de desbordes."""
    preparar_cuentas(url_base_temporal, password_admin=PWD, password_empleado=PWD)
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    nav = Navegador(app)
    assert nav.login("admin@example.com", PWD).status_code == 200
    emails = {"admin": "admin@example.com", "empleado": "empleado@example.com"}
    for rol in ("caja", "deposito", "auditor"):
        emails[rol] = f"{rol}@example.com"
        r = nav.post(
            "/api/v1/usuarios",
            {"nombre": f"Prueba {rol}", "email": emails[rol], "rol": rol, "password": PWD},
        )
        assert r.status_code == 201, r.get_json()
    for n in range(1, 9):
        r = nav.post(
            "/api/v1/productos",
            {
                "nombre": f"Producto de prueba con nombre largo {n}",
                "variantes": [
                    {
                        "sku": f"VARIOS-{n}",
                        "precio_compra": "60",
                        "precio_venta": "100",
                        "stock_inicial": 50,
                    }
                ],
            },
        )
        assert r.status_code == 201, r.get_json()
    variante = r.get_json()["data"]["variantes"][0]["id"]
    venta = {"items": [{"variante_id": variante, "cantidad": 1}], "metodo_pago": "efectivo"}
    assert nav.post("/api/v1/ventas", venta).status_code == 201

    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        r = subprocess.run(  # noqa: S603
            [shutil.which("node"), "tests/js/interfaz.e2e.mjs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=RAIZ,
            timeout=150,
            env={
                **os.environ,
                "BASE": f"http://127.0.0.1:{servidor.server_port}",
                "CLAVE": PWD,
                "ROLES": json.dumps(emails),
            },
        )
    finally:
        servidor.shutdown()
        hilo.join(timeout=10)
        with app.app_context():
            db.engine.dispose()
    assert r.returncode == 0, r.stdout + r.stderr

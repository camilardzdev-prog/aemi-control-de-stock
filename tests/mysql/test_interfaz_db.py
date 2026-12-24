"""Interfaz en un navegador real (Edge): ver los guiones tests/js/*.e2e.mjs de GUIONES.

Se omite en las mismas condiciones que test_navegador_db.py. Está en su propio módulo para
tener su propia base temporal.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from io import BytesIO

from PIL import Image
from werkzeug.serving import make_server

from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas
from tests.mysql.test_navegador_db import PWD, RAIZ, pytestmark  # noqa: F401

GUIONES = ("interfaz", "recuperacion", "cobro", "apariencia", "errores")


def preparar_negocio(url_base_temporal, monkeypatch, secret_fuerte):
    """Aplicación con un usuario por rol, diez productos y una venta. Devuelve (app, emails)."""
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
    for n in range(1, 11):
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
    foto = BytesIO()
    Image.new("RGB", (60, 40), (90, 60, 140)).save(foto, "PNG")
    foto.seek(0)
    r_foto = nav.subir("/api/v1/productos/1/imagen", {"imagen": (foto, "foto.png")})
    assert r_foto.status_code == 200, r_foto.get_json()
    categoria = nav.post("/api/v1/categorias", {"nombre": "Almacén"})
    proveedor = nav.post("/api/v1/proveedores", {"nombre_comercial": "Proveedor de prueba"})
    assert (categoria.status_code, proveedor.status_code) == (201, 201)
    variante = r.get_json()["data"]["variantes"][0]["id"]
    venta = {"items": [{"variante_id": variante, "cantidad": 1}], "metodo_pago": "efectivo"}
    assert nav.post("/api/v1/ventas", venta).status_code == 201
    return app, emails


def correr_guiones(app, emails, guiones):
    """Corre a la vez los guiones de tests/js contra la aplicación; falla si falla alguno."""
    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    entorno = {
        **os.environ,
        "BASE": f"http://127.0.0.1:{servidor.server_port}",
        "CLAVE": PWD,
        "ROLES": json.dumps(emails),
    }
    try:
        procesos = [
            subprocess.Popen(  # noqa: S603
                [shutil.which("node"), f"tests/js/{guion}.e2e.mjs"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                cwd=RAIZ,
                env=entorno,
            )
            for guion in guiones
        ]
        salidas = [p.communicate(timeout=150)[0] for p in procesos]
    finally:
        servidor.shutdown()
        hilo.join(timeout=10)
        with app.app_context():
            db.engine.dispose()
    fallas = [s for p, s in zip(procesos, salidas, strict=True) if p.returncode]
    assert not fallas, "\n".join(fallas)


def test_graficos_celular_y_desbordes(
    url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte
):
    """Gráficos interactivos, navegación del celular por rol y ausencia de desbordes."""
    app, emails = preparar_negocio(url_base_temporal, monkeypatch, secret_fuerte)
    correr_guiones(app, emails, GUIONES)

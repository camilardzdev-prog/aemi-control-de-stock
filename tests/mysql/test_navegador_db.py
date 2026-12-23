"""Recorridos en un navegador real (Edge) contra la aplicación completa y MySQL de prueba.

Requiere Node y playwright-core. Se indica con PLAYWRIGHT_CORE (ruta o file:// del paquete);
sin eso se omite: no es una dependencia del proyecto. Ver tests/js/sistema.e2e.mjs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from werkzeug.serving import make_server

from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = [
    pytest.mark.mysql,
    pytest.mark.skipif(
        not (os.environ.get("PLAYWRIGHT_CORE") and shutil.which("node")),
        reason="PLAYWRIGHT_CORE no definida: pruebas de navegador omitidas",
    ),
]

RAIZ = Path(__file__).resolve().parents[2]
PWD = "frase segura del responsable 2026"


def test_simulacion_de_ventas():
    """Ventas con todas las respuestas simuladas (cotización tardía y venta única)."""
    r = subprocess.run(  # noqa: S603
        [shutil.which("node"), "tests/js/ventas.e2e.mjs"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=RAIZ,
        timeout=90,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_recorridos(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte):
    preparar_cuentas(url_base_temporal, password_admin=PWD, password_empleado=PWD + " b")
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    nav = Navegador(app)
    assert nav.login("admin@example.com", PWD).status_code == 200

    def crear(ruta, cuerpo):
        r = nav.post(ruta, cuerpo)
        assert r.status_code == 201, r.get_json()
        return r.get_json()["data"]

    variante = crear(
        "/api/v1/productos",
        {
            "nombre": "Gaseosa de prueba",
            "variantes": [
                {"sku": "GAS-1", "precio_compra": "40", "precio_venta": "100", "stock_inicial": 300}
            ],
        },
    )["variantes"][0]["id"]
    for nombre, factor, codigo in (("Caja", 12, "BULTO-12"), ("Pack", 6, None)):
        crear(
            f"/api/v1/variantes/{variante}/presentaciones",
            {"nombre": nombre, "factor": factor, "codigo_barras": codigo},
        )
    crear("/api/v1/proveedores", {"nombre_comercial": "Proveedor de prueba"})
    cliente = crear(
        "/api/v1/clientes", {"nombre": "Kiosco de prueba", "condicion": "cuenta_corriente"}
    )

    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        r = subprocess.run(  # noqa: S603
            [shutil.which("node"), "tests/js/sistema.e2e.mjs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=RAIZ,
            timeout=150,
            env={
                **os.environ,
                "BASE": f"http://127.0.0.1:{servidor.server_port}",
                "EMAIL": "admin@example.com",
                "CLAVE": PWD,
                "CLIENTE": cliente["nombre"],
                "VARIANTE": str(variante),
            },
        )
    finally:
        servidor.shutdown()
        hilo.join(timeout=10)
        with app.app_context():
            db.engine.dispose()
    assert r.returncode == 0, r.stdout + r.stderr
    ids = json.loads(r.stdout.strip().splitlines()[-1])

    motor = create_engine(url_base_temporal)
    try:
        with motor.connect() as c:

            def detalle(tabla, columna, id_):
                fila = c.execute(
                    text(
                        f"SELECT cantidad, cantidad_presentacion, factor FROM {tabla} WHERE {columna} = :i"
                    ),
                    {"i": id_},
                ).one()
                return tuple(fila)

            # 5 cajas x12 son 60 unidades en las tres pantallas, con su movimiento.
            assert detalle("detalle_ventas", "venta_id", ids["ventaBultos"]) == (60, 5, 12)
            assert detalle("detalle_pedidos", "pedido_id", ids["pedidoBultos"]) == (60, 5, 12)
            assert detalle("detalle_compras", "compra_id", ids["compraBultos"]) == (60, 5, 12)
            total = c.scalar(
                text("SELECT total FROM compras WHERE id = :i"), {"i": ids["compraBultos"]}
            )
            assert total == Decimal("2415.00")  # 60 x 40,25
            movimientos = c.execute(
                text("SELECT tipo, cantidad FROM movimientos_stock ORDER BY id")
            ).all()
            assert [tuple(m) for m in movimientos] == [
                ("stock_inicial", 300),
                ("salida_venta", 60),
                ("entrada_compra", 60),
                ("salida_venta", 1),
                ("salida_venta", 1),
                ("anulacion_venta", 1),
                ("salida_venta", 60),
                ("perdida", 1),
            ]
            assert c.scalar(text("SELECT stock_actual FROM variantes")) == 238
            assert c.execute(text("SELECT importe FROM cobros")).scalars().all() == [
                Decimal("1500.50")
            ]
            assert not any(conciliacion.verificar(c).values())
    finally:
        motor.dispose()

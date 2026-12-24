"""Recorrido completo del instalador de Windows en una carpeta temporal.

    $env:STOCK_PROBAR_INSTALADOR = "1"; .venv\\Scripts\\python.exe -m pytest tests/mysql/test_instalador_db.py

Usa su propio MySQL, con otra carpeta y otro puerto. Se pide aparte porque baja las dependencias y
tarda cerca de un minuto. No cubre lo que exige ser administrador: servicio de Windows, tareas
programadas, acceso directo e instalación de Python y MySQL con winget.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import uuid
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

import pytest

RAIZ = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("powershell.exe") or "powershell.exe"
CLAVE = "frase segura del responsable 2026"
pytestmark = [
    pytest.mark.mysql,
    pytest.mark.skipif(
        sys.platform != "win32" or os.environ.get("STOCK_PROBAR_INSTALADOR") != "1",
        reason="Se pide con STOCK_PROBAR_INSTALADOR=1, en Windows",
    ),
]

CREAR_CUENTA = """
import sys
from app import create_app
from app.services import instalacion
from app.services.transacciones import ejecutar_transaccion
datos = instalacion.DatosInstalacion(
    negocio_nombre="Comercio de Prueba", admin_nombre="Responsable Prueba",
    admin_email="admin@example.com", admin_password=sys.stdin.read().strip(),
    zona_horaria="America/Argentina/Buenos_Aires")
with create_app().app_context():
    ejecutar_transaccion(lambda s: instalacion.instalar(s, datos, version="prueba"))
"""


def _entorno_limpio() -> dict[str, str]:
    propias = ("DB_", "APP_", "SECRET", "STOCK_", "SESSION_", "MAIL_", "MYSQLDUMP")
    limpio = {k: v for k, v in os.environ.items() if not k.startswith(propias)}
    return {**limpio, "PYTHONIOENCODING": "utf-8"}


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _correr(guion: Path, *argumentos: str, entrada: str = "") -> str:
    # Variables de otra base: si el instalador las usara, trabajaría sobre ella.
    entorno = {**os.environ, "DB_NAME": "otra_base", "DB_PORT": "9", "STOCK_PORT": "9"}
    resultado = subprocess.run(  # noqa: S603
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(guion), *argumentos],
        input=entrada, env=entorno, capture_output=True, encoding="utf-8", errors="replace",
        timeout=170,
    )  # fmt: skip
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    return resultado.stdout


class Cliente:
    def __init__(self, puerto: int):
        self.base = f"http://127.0.0.1:{puerto}"
        # Los navegadores tratan a 127.0.0.1 como seguro; Python no manda la cookie sin esto.
        politica = DefaultCookiePolicy(secure_protocols=("http", "https"))
        self.abrir = build_opener(HTTPCookieProcessor(CookieJar(politica))).open
        html = self.abrir(f"{self.base}/login", timeout=10).read().decode()
        self.token = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        cuerpo = {"email": "admin@example.com", "password": CLAVE}
        self.token = self.pedir("/api/v1/auth/login", cuerpo)["csrf_token"]

    def pedir(self, ruta: str, cuerpo: dict | None = None) -> dict:
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        encabezados = {
            "Content-Type": "application/json",
            "X-CSRFToken": self.token,
            "Idempotency-Key": str(uuid.uuid4()),
        }
        pedido = Request(self.base + ruta, data=datos, headers=encabezados)  # noqa: S310
        return json.loads(self.abrir(pedido, timeout=10).read())


@pytest.fixture
def destino(tmp_path):
    carpeta = tmp_path / "Aemi Prueba"
    yield carpeta
    if (carpeta / "instalador" / "desinstalar.ps1").exists():  # falló a mitad de camino
        subprocess.run(  # noqa: S603
            [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(carpeta / "instalador" / "desinstalar.ps1"), "-BorrarDatos"],
            input="BORRAR TODO\n", text=True, timeout=120, check=False,
        )  # fmt: skip


def test_instalar_repetir_quitar_y_recuperar(destino):
    instalar = RAIZ / "instalador" / "instalar.ps1"
    web = _puerto()
    opciones = ("-ModoPrueba", "-Destino", str(destino), "-PuertoWeb", str(web),
                "-PuertoMySQL", str(_puerto()))  # fmt: skip

    # 1. Instalación nueva
    salidas = [_correr(instalar, *opciones)]
    env = destino / "instance" / ".env"
    claves = dict(re.findall(r"^(\w*(?:PASSWORD|SECRET_KEY))=(\S+)$", env.read_text("utf-8"), re.M))
    assert set(claves) == {"SECRET_KEY", "DB_APP_PASSWORD", "DB_MIGRATOR_PASSWORD", "DB_BACKUP_PASSWORD"}  # fmt: skip
    assert len(set(claves.values())) == 4
    raiz_mysql = re.search(r"^password=(\S+)", (destino / "mysql/admin.cnf").read_text(), re.M)[1]
    subprocess.run(  # noqa: S603
        [str(destino / ".venv/Scripts/python.exe"), "-c", CREAR_CUENTA],
        input=CLAVE, text=True, cwd=destino, check=True, timeout=60,
        env=_entorno_limpio(),
    )  # fmt: skip
    cliente = Cliente(web)
    producto = cliente.pedir(
        "/api/v1/productos",
        {"nombre": "Remera", "variantes": [
            {"sku": "R1", "precio_compra": 100, "precio_venta": 200, "stock_inicial": 10}]},
    )["data"]  # fmt: skip
    variante = producto["variantes"][0]["id"]
    venta = {"items": [{"variante_id": variante, "cantidad": 3}], "metodo_pago": "efectivo"}
    cliente.pedir("/api/v1/ventas", venta)

    def stock() -> int:
        datos = Cliente(web).pedir(f"/api/v1/productos/{producto['id']}")["data"]
        return datos["variantes"][0]["stock_actual"]

    assert stock() == 7
    huella = hashlib.sha256(env.read_bytes()).hexdigest()

    # 2. Repetirla no cambia claves ni datos, y respalda antes
    respaldos = len(list((destino / "instance/backups").glob("*.sql")))
    salidas.append(_correr(instalar, *opciones))
    assert hashlib.sha256(env.read_bytes()).hexdigest() == huella
    assert stock() == 7
    assert len(list((destino / "instance/backups").glob("*.sql"))) == respaldos + 2
    verificar = subprocess.run(  # noqa: S603
        [str(destino / ".venv/Scripts/flask.exe"), "stock", "verificar"], cwd=destino, timeout=60,
        capture_output=True, encoding="utf-8", errors="replace",
        env=_entorno_limpio(),
    )  # fmt: skip
    assert verificar.returncode == 0, verificar.stdout

    # 3. Quitarla conserva base, configuración y respaldos
    salidas.append(_correr(destino / "instalador" / "desinstalar.ps1"))
    assert not (destino / "app").exists() and not (destino / ".venv").exists()
    assert (destino / "mysql/datos/ibdata1").exists() and env.exists()
    with pytest.raises(URLError):
        Cliente(web)

    # 4. Volver a instalar en la misma carpeta recupera todo
    salidas.append(_correr(instalar, *opciones))
    assert stock() == 7

    # Ninguna clave quedó en pantalla ni en los registros
    registros = [p.read_text("utf-8", "replace") for p in (destino / "instance/logs").iterdir()]
    registros.append((destino / "mysql/mysql.log").read_text("utf-8", "replace"))
    for texto in salidas + registros:
        assert not [k for k, v in {**claves, "root": raiz_mysql, "cuenta": CLAVE}.items() if v in texto]  # fmt: skip

    # 5. Borrar todo exige la frase exacta
    quitar = destino / "instalador" / "desinstalar.ps1"
    with pytest.raises(AssertionError, match="No se cambió nada"):
        _correr(quitar, "-BorrarDatos", entrada="borrar todo\n")
    assert stock() == 7
    _correr(quitar, "-BorrarDatos", entrada="BORRAR TODO\n")
    assert not destino.exists()

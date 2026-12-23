"""Respaldo y restauración en un MySQL con GTID activo.

Levanta su propio servidor (otro puerto, otra carpeta de datos, solo 127.0.0.1) con los
binarios instalados y lo borra al final: no usa ni configura el servidor de la instalación.
Se omite si mysqld no está junto a mysqldump.
"""

from __future__ import annotations

import re
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import OperationalError

from app.services import conciliacion, esquema, respaldo
from tests.mysql.test_integridad_db import _mov, _stock

pytestmark = pytest.mark.mysql
RAIZ = Path(__file__).resolve().parents[2]
BASE = "aemicode_stock_test_gtid"
COPIA = "aemicode_stock_test_gtid_copia"


def _url(puerto: int, base: str | None = None) -> URL:
    return URL.create(
        "mysql+pymysql",
        "root",
        host="127.0.0.1",
        port=puerto,
        database=base,
        query={"charset": "utf8mb4"},
    )


@pytest.fixture(scope="module")
def servidor(tmp_path_factory):
    """(carpeta de binarios, puerto) de un MySQL temporal con gtid_mode=ON y binlog."""
    try:
        dump = Path(respaldo.ubicar_mysqldump())
    except respaldo.RespaldoError:
        pytest.skip("Falta mysqldump")
    mysqld = dump.with_name("mysqld" + dump.suffix)
    if not mysqld.is_file():
        pytest.skip("Falta mysqld junto a mysqldump")
    carpeta = tmp_path_factory.mktemp("gtid")
    comun = [str(mysqld), "--no-defaults", f"--datadir={carpeta / 'datos'}"]
    subprocess.run(  # noqa: S603
        [*comun, "--initialize-insecure", f"--log-error={carpeta / 'inicio.log'}"],
        check=True,
        timeout=90,
    )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    proceso = subprocess.Popen(  # noqa: S603
        [
            *comun,
            f"--port={puerto}",
            "--bind-address=127.0.0.1",
            "--mysqlx=OFF",
            "--server-id=1",
            "--gtid-mode=ON",
            "--enforce-gtid-consistency=ON",
            f"--log-error={carpeta / 'servidor.log'}",
            *([] if dump.suffix else [f"--socket={carpeta / 's.sock'}"]),
        ]
    )
    admin = create_engine(_url(puerto), isolation_level="AUTOCOMMIT")
    try:
        for _ in range(120):
            try:
                with admin.connect() as c:
                    assert c.scalar(text("SELECT @@gtid_mode")) == "ON"
                break
            except OperationalError:
                assert proceso.poll() is None, (carpeta / "servidor.log").read_text("utf-8")
                time.sleep(0.25)
        else:
            pytest.fail("El MySQL temporal no arrancó")
        yield dump.parent, puerto
    finally:
        try:
            with admin.connect() as c:
                c.execute(text("SHUTDOWN"))
        except OperationalError:
            proceso.terminate()
        admin.dispose()
        try:
            proceso.wait(30)
        except subprocess.TimeoutExpired:
            proceso.kill()
            proceso.wait(10)
        # pytest conservaría ~200 MB por corrida. En Windows, mysqld tarda en soltar los archivos.
        for _ in range(40):
            shutil.rmtree(carpeta, ignore_errors=True)
            if not carpeta.exists():
                break
            time.sleep(0.25)


def _permisos_de_respaldo() -> str:
    """El GRANT real de la plantilla: si cambia, esta prueba lo sigue."""
    plantilla = (RAIZ / "sql" / "grants.sql.template").read_text(encoding="utf-8")
    [permisos] = re.findall(r"GRANT ([A-Z, ]+)\s+ON `__DB_NAME__`\.\* TO 'stock_backup'", plantilla)
    return permisos


def test_respaldar_y_restaurar_con_gtid(servidor, tmp_path, monkeypatch, app):
    binarios, puerto = servidor
    admin = create_engine(_url(puerto), isolation_level="AUTOCOMMIT")
    clave = secrets.token_urlsafe(24)
    with admin.connect() as c:
        for base in (BASE, COPIA):
            c.execute(text(f"CREATE DATABASE `{base}` CHARACTER SET utf8mb4"))
        for host in ("127.0.0.1", "localhost"):
            c.execute(text(f"CREATE USER 'stock_backup'@'{host}' IDENTIFIED BY '{clave}'"))
            c.execute(
                text(f"GRANT {_permisos_de_respaldo()} ON `{BASE}`.* TO 'stock_backup'@'{host}'")
            )
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.attributes["configurar_logging"] = False
    cfg.attributes["url"] = _url(puerto, BASE)
    command.upgrade(cfg, "head")
    origen = create_engine(_url(puerto, BASE))
    with origen.begin() as c:
        c.execute(text("INSERT INTO usuarios (id, nombre, email, password_hash, rol) VALUES (1, 'Prueba', 'gtid@example.com', 'x', 'admin')"))  # fmt: skip
        c.execute(text("INSERT INTO productos (id, nombre) VALUES (1, 'Producto')"))
        c.execute(text("INSERT INTO variantes (id, producto_id, sku, precio_compra, precio_venta) VALUES (1, 1, 'G-1', 5, 10)"))  # fmt: skip
        _mov(c, "stock_inicial", 1, 10, 0)

    for nombre, valor in {
        "DB_NAME": BASE,
        "DB_BACKUP_USER": "stock_backup",
        "DB_BACKUP_PASSWORD": clave,
        "DB_HOST": "127.0.0.1",
        "DB_PORT": str(puerto),
    }.items():
        monkeypatch.setenv(nombre, valor)
    # Con el valor por defecto (AUTO) mysqldump exige RELOAD o FLUSH_TABLES y falla acá.
    with app.app_context():
        archivo = respaldo.crear(str(tmp_path))
    contenido = archivo.read_text(encoding="utf-8")
    assert "GTID_PURGED" not in contenido and "SQL_LOG_BIN" not in contenido

    # Mismo servidor, que ya ejecutó esas transacciones: con GTID_PURGED daría error 3546.
    cliente = binarios / ("mysql" + Path(respaldo.ubicar_mysqldump()).suffix)
    with archivo.open("rb") as flujo:
        r = subprocess.run(  # noqa: S603
            [str(cliente), "--no-defaults", "-h127.0.0.1", f"-P{puerto}", "-uroot", COPIA],
            stdin=flujo,
            capture_output=True,
            timeout=90,
        )
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    copia = create_engine(_url(puerto, COPIA))
    try:
        with copia.connect() as c:
            assert esquema.tablas_faltantes(c) == []
            assert esquema.diferencias_de_triggers(esquema.triggers_visibles(c)) == []
            assert not any(conciliacion.verificar(c).values())
        with copia.begin() as c:
            _mov(c, "ajuste_negativo", -1, 4, 10)
        assert _stock(copia) == 6 and _stock(origen) == 10
    finally:
        for motor in (copia, origen, admin):
            motor.dispose()

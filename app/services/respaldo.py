"""Respaldo de la base con mysqldump (usuario de respaldos, mínimo privilegio).

- Credenciales: se escriben en un archivo de opciones temporal con permisos del usuario
  actual y se borran siempre; nunca van en la línea de comandos ni en el log.
- El volcado incluye triggers y se verifica: tablas presentes y "Dump completed".
- La restauración se hace a mano (ver docs/BACKUPS.md): es una operación destructiva que
  debe decidir y ejecutar una persona con la cuenta de administración de MySQL.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from flask import current_app

from app.config import ConfigError
from app.models import Base

TABLAS_ESPERADAS = frozenset(Base.metadata.tables) | {"alembic_version"}
_CREAR_TABLA = re.compile(rb"^CREATE TABLE `([^`]+)`")
RUTAS_MYSQLDUMP = (
    r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqldump.exe",
    r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe",
    "/usr/bin/mysqldump",
    "/usr/local/bin/mysqldump",
)


class RespaldoError(RuntimeError):
    pass


def ubicar_mysqldump() -> str:
    configurado = os.environ.get("MYSQLDUMP_PATH", "").strip()
    if configurado:
        if not Path(configurado).is_file():
            raise RespaldoError(f"MYSQLDUMP_PATH no existe: {configurado}")
        return configurado
    for ruta in (shutil.which("mysqldump"), *RUTAS_MYSQLDUMP):
        if ruta and Path(ruta).is_file():
            return ruta
    raise RespaldoError("No se encontró mysqldump. Definí MYSQLDUMP_PATH en instance/.env.")


def _requerido(nombre: str) -> str:
    valor = os.environ.get(nombre, "").strip()
    if not valor:
        raise ConfigError(f"Falta {nombre} en instance/.env.")
    return valor


def _citar(valor: str) -> str:
    """Valor entre comillas para el archivo de opciones de MySQL."""
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def crear(destino: str | None = None) -> Path:
    carpeta = Path(destino) if destino else Path(current_app.instance_path) / "backups"
    carpeta.mkdir(parents=True, exist_ok=True)
    base = _requerido("DB_NAME")
    with tempfile.TemporaryDirectory(dir=carpeta, prefix=".respaldo-") as temporal:
        archivo = Path(temporal) / "volcado.part"
        _volcar(base, archivo)
        _validar(archivo)
        nombre = f"{base}_{datetime.now():%Y%m%d_%H%M%S_%f}_{Path(temporal).name[-8:]}.sql"
        return archivo.replace(carpeta / nombre)


def _volcar(base: str, archivo: Path) -> None:
    descriptor, opciones = tempfile.mkstemp(suffix=".cnf")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            lineas = {
                "user": _requerido("DB_BACKUP_USER"),
                "password": _citar(os.environ.get("DB_BACKUP_PASSWORD", "")),
                "host": os.environ.get("DB_HOST", "127.0.0.1"),
                "port": os.environ.get("DB_PORT", "3306"),
            }
            f.write("[client]\n" + "".join(f"{k}={v}\n" for k, v in lineas.items()))
        resultado = subprocess.run(  # noqa: S603 - ejecutable y argumentos controlados
            [
                ubicar_mysqldump(),
                f"--defaults-extra-file={opciones}",
                "--single-transaction",
                "--routines",
                "--triggers",
                "--no-tablespaces",
                "--hex-blob",
                "--default-character-set=utf8mb4",
                f"--result-file={archivo}",
                base,
            ],
            capture_output=True,
            text=True,
            timeout=3600,
        )
    finally:
        Path(opciones).unlink(missing_ok=True)

    if resultado.returncode != 0:
        archivo.unlink(missing_ok=True)
        current_app.logger.error("mysqldump falló con código %s", resultado.returncode)
        raise RespaldoError(
            f"mysqldump falló (código {resultado.returncode}). Revisá DB_BACKUP_USER."
        )


def _validar(archivo: Path) -> None:
    tablas = set()
    final = b""
    inicio = True
    with archivo.open("rb") as flujo:
        while bloque := flujo.readline(65536):
            # Una fila INSERT larga puede ocupar varios bloques. Solo leer cabeceras.
            if inicio and (match := _CREAR_TABLA.match(bloque)):
                nombre = match[1].decode("utf-8", errors="replace")
                if nombre in tablas:
                    raise RespaldoError(f"Tabla repetida en el respaldo: {nombre}.")
                tablas.add(nombre)
            if bloque.strip():
                final = bloque.strip() if inicio else b""
            inicio = bloque.endswith(b"\n")
    faltan = sorted(TABLAS_ESPERADAS - tablas)
    if faltan:
        raise RespaldoError("Faltan tablas en el respaldo: " + ", ".join(faltan))
    if not final.startswith(b"-- Dump completed on "):
        raise RespaldoError("Falta el cierre de mysqldump. No uses este respaldo.")

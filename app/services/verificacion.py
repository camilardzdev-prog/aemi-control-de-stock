"""Chequeo integral de una instalación (`flask stock verificar`).

Pensado para que el negocio pueda auditar su propia instalación sin asistencia:
conexión, versión del esquema, instalación, conciliación del stock y privilegios.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from flask import current_app
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.services import conciliacion

TABLAS_INMUTABLES = (
    "movimientos_stock",
    "auditoria",
    "detalle_ventas",
    "detalle_compras",
    "detalle_pedidos",
    "imputaciones",
)
_GRANT = re.compile(r"^GRANT (.+?) ON (\S+) TO ")


@dataclass(frozen=True)
class Chequeo:
    nombre: str
    ok: bool
    detalle: str


def version_esperada() -> str | None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.config import PROJECT_ROOT

    return ScriptDirectory.from_config(Config(str(PROJECT_ROOT / "alembic.ini"))).get_current_head()


def privilegios_excesivos(grants: list[str]) -> list[str]:
    """Privilegios de la cuenta de la app que exceden el mínimo esperado."""
    problemas = []
    for linea in grants:
        m = _GRANT.match(linea)
        if not m:
            continue
        privilegios, objetivo = m.group(1), m.group(2).replace("`", "")
        if privilegios.strip() == "USAGE":
            continue
        if "ALL PRIVILEGES" in privilegios or objetivo.endswith(".*"):
            problemas.append(f"privilegios amplios: {privilegios} ON {objetivo}")
            continue
        tabla = objetivo.split(".")[-1]
        extra = {p.strip() for p in privilegios.split(",")} - {"SELECT", "INSERT"}
        if tabla in TABLAS_INMUTABLES and extra:
            problemas.append(f"{tabla}: {', '.join(sorted(extra))} (debe ser solo SELECT, INSERT)")
        if {"DROP", "ALTER", "CREATE", "TRIGGER", "GRANT OPTION"} & {
            p.strip() for p in privilegios.split(",")
        }:
            problemas.append(f"{tabla}: privilegios de esquema ({privilegios})")
    return problemas


def ejecutar_chequeos() -> list[Chequeo]:
    chequeos: list[Chequeo] = []
    cfg = current_app.config

    if cfg["APP_ENV"] == "production" and not cfg["SESSION_COOKIE_SECURE"]:
        chequeos.append(
            Chequeo(
                "configuracion", True, "OK, con advertencia: cookie sin HTTPS (solo red local)."
            )
        )
    else:
        chequeos.append(Chequeo("configuracion", True, f"entorno {cfg['APP_ENV']}"))

    try:
        conexion = db.engine.connect()
    except SQLAlchemyError as exc:
        chequeos.append(
            Chequeo("conexion", False, f"sin conexión a MySQL ({exc.__class__.__name__})")
        )
        return chequeos

    with conexion:
        chequeos.append(Chequeo("conexion", True, "MySQL responde"))

        esperada = version_esperada()
        try:
            aplicada = conexion.execute(text("SELECT version_num FROM alembic_version")).scalar()
        except SQLAlchemyError:
            aplicada = None
        chequeos.append(
            Chequeo(
                "esquema",
                aplicada == esperada,
                f"aplicada {aplicada}, esperada {esperada}"
                + ("" if aplicada == esperada else " -> ejecutar `flask stock migrar`"),
            )
        )
        if aplicada != esperada:
            return chequeos

        instalado = conexion.execute(
            text("SELECT COUNT(*) FROM configuracion WHERE clave = 'instalacion'")
        ).scalar()
        admins = conexion.execute(
            text("SELECT COUNT(*) FROM usuarios WHERE rol = 'admin' AND activo = 1")
        ).scalar()
        chequeos.append(
            Chequeo(
                "instalacion",
                bool(instalado and admins),
                f"{admins} administrador(es) activo(s)"
                if instalado
                else "no instalado -> ejecutar `flask stock instalar`",
            )
        )

        resultado = conciliacion.verificar(conexion)
        descuadres = len(resultado["saldos_descuadrados"]) + len(resultado["cadena_rota"])
        chequeos.append(
            Chequeo(
                "conciliacion_stock",
                descuadres == 0,
                "stock = suma de movimientos en todas las variantes"
                if descuadres == 0
                else f"{descuadres} diferencia(s) detectada(s)",
            )
        )

        grants = [fila[0] for fila in conexion.execute(text("SHOW GRANTS"))]
        excesos = privilegios_excesivos(grants)
        chequeos.append(
            Chequeo(
                "privilegios_app",
                not excesos,
                "mínimo privilegio" if not excesos else "; ".join(excesos),
            )
        )
    return chequeos

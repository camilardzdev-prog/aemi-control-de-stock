"""Chequeo integral de una instalación (`flask stock verificar`).

Pensado para que el negocio pueda auditar su propia instalación sin asistencia:
conexión, versión del esquema, tablas y triggers, instalación, conciliación del stock,
último respaldo y privilegios.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime

from flask import current_app
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.services import conciliacion, esquema, respaldo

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
    # False: no se pudo comprobar. No es un OK (y el comando termina con error).
    verificado: bool = True

    @property
    def estado(self) -> str:
        return "SIN VERIFICAR" if not self.verificado else "OK" if self.ok else "FALLA"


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


_GRANT_PLANTILLA = re.compile(r"^GRANT (.+?)\s+ON `__DB_NAME__`\.`(\w+)`\s+TO ", re.MULTILINE)


def permisos_esperados(plantilla: str | None = None) -> dict[str, set[str]]:
    """Privilegios por tabla que otorga sql/grants_app.sql.template (la fuente de verdad)."""
    if plantilla is None:
        from app.config import PROJECT_ROOT

        plantilla = (PROJECT_ROOT / "sql" / "grants_app.sql.template").read_text(encoding="utf-8")
    esperados: dict[str, set[str]] = {}
    for privilegios, tabla in _GRANT_PLANTILLA.findall(plantilla):
        esperados.setdefault(tabla, set()).update(p.strip() for p in privilegios.split(","))
    return esperados


def _base_coincide(patron: str, base: str) -> bool:
    """Compara el nombre de base de un GRANT (admite comodines % y _) con la base."""
    regex, i = "", 0
    while i < len(patron):
        c = patron[i]
        if c == "\\" and i + 1 < len(patron):
            regex += re.escape(patron[i + 1])
            i += 2
            continue
        regex += ".*" if c == "%" else "." if c == "_" else re.escape(c)
        i += 1
    return re.fullmatch(regex, base) is not None


def privilegios_faltantes(
    grants: list[str], base: str, esperados: dict[str, set[str]]
) -> list[str]:
    """Tablas en las que la cuenta de la app no tiene lo que otorga grants_app.

    Detecta que falte volver a ejecutar la plantilla después de una migración que agregó
    tablas (por ejemplo la 0003): sin esto la app arranca pero falla al usar esas tablas.
    """
    actuales: dict[str, set[str]] = {}
    toda_la_base: set[str] = set()
    for linea in grants:
        m = _GRANT.match(linea)
        if not m:
            continue
        privilegios = {p.strip() for p in m.group(1).split(",")}
        if "ALL PRIVILEGES" in privilegios:
            privilegios = {"SELECT", "INSERT", "UPDATE", "DELETE"}
        esquema, _, tabla = m.group(2).replace("`", "").partition(".")
        if esquema != "*" and not _base_coincide(esquema, base):
            continue
        if tabla == "*":
            toda_la_base |= privilegios
        else:
            actuales.setdefault(tabla, set()).update(privilegios)
    problemas = []
    for tabla, requeridos in sorted(esperados.items()):
        faltan = requeridos - actuales.get(tabla, set()) - toda_la_base
        if faltan:
            problemas.append(f"{tabla}: falta {', '.join(sorted(faltan))}")
    return problemas


def permisos_faltantes_app(conexion) -> list[str]:
    """Compara SHOW GRANTS de la cuenta conectada con sql/grants_app.sql.template."""
    grants = [fila[0] for fila in conexion.execute(text("SHOW GRANTS"))]
    base = conexion.execute(text("SELECT DATABASE()")).scalar() or ""
    return privilegios_faltantes(grants, base, permisos_esperados())


def _chequear_tablas(conexion, faltantes: list[str]) -> Chequeo:
    """MySQL oculta las tablas sobre las que la cuenta no tiene permisos: no verla no prueba
    que falte."""
    faltan = esquema.tablas_faltantes(conexion)
    sin_permiso = {problema.split(":")[0] for problema in faltantes}
    if faltan and sin_permiso.issuperset(faltan):
        return Chequeo(
            "tablas",
            False,
            "la cuenta de la aplicación no tiene permisos para ver "
            + ", ".join(faltan)
            + " (ver permisos_app)",
            verificado=False,
        )
    return Chequeo(
        "tablas",
        not faltan,
        f"las {len(esquema.TABLAS)} del esquema" if not faltan else "faltan " + ", ".join(faltan),
    )


def _chequear_triggers(conexion) -> Chequeo:
    """La cuenta de la aplicación no puede ver triggers (mínimo privilegio, y está bien).

    MySQL no avisa: devuelve cero filas. Se consulta entonces con la cuenta de respaldos, que
    ya tiene TRIGGER para mysqldump. Si no se puede, se informa que quedó sin verificar.
    """
    encontrados = esquema.triggers_visibles(conexion)
    if not encontrados:
        usuario = os.environ.get("DB_BACKUP_USER", "").strip()
        if not usuario:
            return Chequeo(
                "triggers",
                False,
                "falta DB_BACKUP_USER en instance/.env (la cuenta de la app no puede verlos)",
                verificado=False,
            )
        url = db.engine.url.set(
            username=usuario, password=os.environ.get("DB_BACKUP_PASSWORD") or None
        )
        motor = create_engine(url, connect_args={"connect_timeout": 5})
        try:
            with motor.connect() as respaldos:
                encontrados = esquema.triggers_visibles(respaldos)
        except SQLAlchemyError as exc:
            return Chequeo(
                "triggers",
                False,
                f"no se pudo conectar con DB_BACKUP_USER ({exc.__class__.__name__})",
                verificado=False,
            )
        finally:
            motor.dispose()
        if not encontrados:
            return Chequeo(
                "triggers",
                False,
                "no hay ninguno, o DB_BACKUP_USER no tiene el privilegio TRIGGER "
                "(sql/grants.sql.template). Sin triggers el stock no se actualiza",
            )
    problemas = esquema.diferencias_de_triggers(encontrados)
    return Chequeo(
        "triggers",
        not problemas,
        f"los {len(esquema.TRIGGERS)} que protegen el stock y el historial"
        if not problemas
        else "; ".join(problemas),
    )


def _chequear_respaldo() -> Chequeo:
    archivo = respaldo.ultimo()
    if archivo is None:
        return Chequeo(
            "ultimo_respaldo",
            True,
            "OK, con advertencia: no hay respaldos en instance/backups (`flask stock backup`).",
        )
    try:
        version = respaldo.validar(archivo)
    except (respaldo.RespaldoError, OSError) as exc:
        return Chequeo("ultimo_respaldo", False, f"{archivo.name}: {exc}")
    dias = (datetime.now() - datetime.fromtimestamp(archivo.stat().st_mtime)).days
    detalle = f"{archivo.name}: completo, esquema {version}, de hace {dias} día(s)"
    return Chequeo("ultimo_respaldo", True, detalle)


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

        esperada = esquema.version_esperada()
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

        faltantes = permisos_faltantes_app(conexion)
        tablas = _chequear_tablas(conexion, faltantes)
        chequeos.append(tablas)
        chequeos.append(_chequear_triggers(conexion))
        if tablas.ok:
            chequeos += _chequear_datos(conexion)
        chequeos.append(_chequear_respaldo())
        chequeos += _chequear_permisos(conexion, faltantes)
    return chequeos


def _chequear_datos(conexion) -> list[Chequeo]:
    chequeos = []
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
    return chequeos


def _chequear_permisos(conexion, faltantes: list[str]) -> list[Chequeo]:
    chequeos = []
    grants = [fila[0] for fila in conexion.execute(text("SHOW GRANTS"))]
    excesos = privilegios_excesivos(grants)
    chequeos.append(
        Chequeo(
            "privilegios_app",
            not excesos,
            "mínimo privilegio" if not excesos else "; ".join(excesos),
        )
    )
    chequeos.append(
        Chequeo(
            "permisos_app",
            not faltantes,
            "completos según sql/grants_app.sql.template"
            if not faltantes
            else "; ".join(faltantes)
            + " -> ejecutar sql/grants_app.sql.template como administrador de MySQL",
        )
    )
    return chequeos

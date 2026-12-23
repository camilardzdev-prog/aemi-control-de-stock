"""Objetos que una base completa tiene que tener: tablas y triggers.

Los triggers sostienen el sistema (actualizan el stock e impiden modificar el historial) y
son lo primero que se pierde sin aviso: mysqldump los omite, sin error, si la cuenta no tiene
el privilegio TRIGGER. Por eso se controlan por nombre en cada respaldo y en
``flask stock verificar``. ``tests/unit/test_esquema.py`` comprueba que esta lista coincida
con lo que crean las migraciones.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.models import Base

TABLAS = frozenset(Base.metadata.tables) | {"alembic_version"}

# nombre -> tabla, momento y evento
TRIGGERS: dict[str, tuple[str, str, str]] = {
    **{
        f"trg_{tabla}_{sufijo}": (tabla, "BEFORE", evento)
        for tabla in (
            "movimientos_stock",
            "auditoria",
            "detalle_ventas",
            "detalle_compras",
            "detalle_pedidos",
            "imputaciones",
            "ventas",
            "compras",
            "pedidos",
            "cobros",
        )
        for sufijo, evento in (("bu", "UPDATE"), ("bd", "DELETE"))
    },
    "trg_variantes_bi": ("variantes", "BEFORE", "INSERT"),
    "trg_variantes_bu": ("variantes", "BEFORE", "UPDATE"),
    "trg_movimientos_stock_bi": ("movimientos_stock", "BEFORE", "INSERT"),
    "trg_movimientos_stock_ai": ("movimientos_stock", "AFTER", "INSERT"),
}


def version_esperada() -> str | None:
    """Última migración incluida en el código."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.config import PROJECT_ROOT

    return ScriptDirectory.from_config(Config(str(PROJECT_ROOT / "alembic.ini"))).get_current_head()


def tablas_faltantes(conexion: Connection) -> list[str]:
    presentes = conexion.scalars(
        text("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
    )
    return sorted(TABLAS - set(presentes))


def triggers_visibles(conexion: Connection) -> dict[str, tuple[str, str, str]]:
    """Triggers que la cuenta conectada puede ver (MySQL exige el privilegio TRIGGER)."""
    filas = conexion.execute(
        text(
            "SELECT TRIGGER_NAME, EVENT_OBJECT_TABLE, ACTION_TIMING, EVENT_MANIPULATION "
            "FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE()"
        )
    )
    return {f[0]: (f[1], f[2], f[3]) for f in filas}


def diferencias_de_triggers(encontrados: dict[str, tuple[str, str, str]]) -> list[str]:
    problemas = [f"falta {n}" for n in sorted(TRIGGERS.keys() - encontrados.keys())]
    problemas += [
        f"{n} no corresponde a {' '.join(TRIGGERS[n])}"
        for n in sorted(TRIGGERS.keys() & encontrados.keys())
        if encontrados[n] != TRIGGERS[n]
    ]
    return problemas


def triggers_bloqueados_por_binlog(conexion: Connection) -> bool:
    """MySQL rechaza (1419) los triggers de una cuenta sin SUPER si el binlog está activo."""
    binlog, confiar = conexion.execute(
        text("SELECT @@global.log_bin, @@global.log_bin_trust_function_creators")
    ).one()
    if not binlog or confiar:
        return False
    permisos = conexion.scalars(text("SHOW GRANTS")).all()
    return not any(" ON *.* " in p and ("SUPER" in p or "ALL PRIVILEGES" in p) for p in permisos)

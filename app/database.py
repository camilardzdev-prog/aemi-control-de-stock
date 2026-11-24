"""Base declarativa, convenciones de nombres y tipos comunes del esquema.

Vive fuera de app.models para evitar importaciones circulares con app.extensions.
"""

from __future__ import annotations

from sqlalchemy import MetaData, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import DeclarativeBase

# Nombres determinísticos para índices y restricciones (en MySQL los nombres de
# CHECK y FOREIGN KEY son únicos por esquema).
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Opciones de tabla comunes
TABLE_OPTS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}

# Tipos
ID = mysql.BIGINT(unsigned=True)
MONEY = mysql.DECIMAL(14, 2)
DT6 = mysql.DATETIME(fsp=6)

# Valores por defecto del servidor
AHORA = text("CURRENT_TIMESTAMP(6)")
AHORA_ON_UPDATE = text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)")
VERDADERO = text("1")
UNO = text("1")
CERO = text("0")
# Para columnas DECIMAL(14,2): MySQL informa el default con la escala completa ("0.00").
# Declararlo igual evita diferencias falsas en `alembic check` / autogenerate.
CERO_MONEY = text("0.00")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

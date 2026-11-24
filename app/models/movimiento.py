"""Libro mayor de stock (inmutable).

Invariantes garantizadas por la base de datos (migración 0001):
- ``stock_posterior = stock_anterior + signo * cantidad`` (CHECK).
- El signo es coherente con el tipo (CHECK).
- ``stock_anterior`` coincide con el stock actual de la variante (trigger BEFORE INSERT).
- Al insertar, la variante pasa a ``stock_posterior`` (trigger AFTER INSERT).
- No se puede modificar ni borrar un movimiento (triggers + GRANTs).
Por lo tanto, para cada variante: ``stock_actual = Σ (signo * cantidad)``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, DT6, ID, TABLE_OPTS
from app.extensions import db

TIPOS_ENTRADA = (
    "stock_inicial",
    "entrada_compra",
    "anulacion_venta",
    "ajuste_positivo",
    "devolucion_cliente",
)
TIPOS_SALIDA = (
    "salida_venta",
    "ajuste_negativo",
    "perdida",
    "danado",
    "devolucion_proveedor",
)
TIPOS_MOVIMIENTO = TIPOS_ENTRADA + TIPOS_SALIDA
REFERENCIAS = ("venta", "compra", "ajuste", "importacion")


def _lista_sql(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class MovimientoStock(db.Model):
    __tablename__ = "movimientos_stock"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_movimientos_stock_variante_id_variantes"),
        nullable=False,
    )
    usuario_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("usuarios.id", name="fk_movimientos_stock_usuario_id_usuarios"),
        nullable=False,
    )
    tipo: Mapped[str] = mapped_column(
        Enum(*TIPOS_MOVIMIENTO, name="tipo_movimiento"), nullable=False
    )
    signo: Mapped[int] = mapped_column(mysql.TINYINT, nullable=False)
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)
    stock_anterior: Mapped[int] = mapped_column(Integer, nullable=False)
    stock_posterior: Mapped[int] = mapped_column(Integer, nullable=False)
    motivo: Mapped[str] = mapped_column(String(255), nullable=False)
    referencia_tipo: Mapped[str | None] = mapped_column(Enum(*REFERENCIAS, name="referencia_tipo"))
    referencia_id: Mapped[int | None] = mapped_column(ID)
    clave_idempotencia: Mapped[str] = mapped_column(String(80), nullable=False)
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("clave_idempotencia", name="uq_movimientos_stock_clave_idempotencia"),
        Index("ix_movimientos_stock_variante_id_id", "variante_id", "id"),
        Index("ix_movimientos_stock_tipo_fecha", "tipo", "fecha"),
        Index("ix_movimientos_stock_fecha", "fecha"),
        Index("ix_movimientos_stock_usuario_id_fecha", "usuario_id", "fecha"),
        Index("ix_movimientos_stock_referencia", "referencia_tipo", "referencia_id"),
        CheckConstraint("cantidad > 0", name="cantidad_positiva"),
        CheckConstraint("stock_anterior >= 0", name="anterior_no_negativo"),
        CheckConstraint("stock_posterior >= 0", name="posterior_no_negativo"),
        CheckConstraint(
            "stock_posterior = stock_anterior + signo * cantidad", name="aritmetica_exacta"
        ),
        CheckConstraint(
            f"(signo = 1 AND tipo IN ({_lista_sql(TIPOS_ENTRADA)})) OR "
            f"(signo = -1 AND tipo IN ({_lista_sql(TIPOS_SALIDA)}))",
            name="signo_segun_tipo",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(motivo)) > 0", name="motivo_obligatorio"),
        CheckConstraint(
            "(referencia_tipo IS NULL AND referencia_id IS NULL) OR "
            "(referencia_tipo IS NOT NULL AND referencia_id IS NOT NULL)",
            name="referencia_completa",
        ),
        TABLE_OPTS,
    )

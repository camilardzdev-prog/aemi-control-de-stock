"""Ventas. Nunca se borran; una venta solo puede anularse (con movimientos compensatorios).

``detalle_ventas`` es inmutable (triggers). ``ventas`` solo admite la transición
confirmada -> anulada (trigger ``trg_ventas_bu``).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, CERO_MONEY, DT6, ID, MONEY, TABLE_OPTS
from app.extensions import db

ESTADOS_VENTA = ("confirmada", "anulada")
METODOS_PAGO = ("efectivo", "debito", "credito", "transferencia", "otro")


class Venta(db.Model):
    __tablename__ = "ventas"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    numero: Mapped[int] = mapped_column(mysql.INTEGER(unsigned=True), nullable=False)
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_ventas_usuario_id_usuarios"), nullable=False
    )
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False)
    cliente_nombre: Mapped[str | None] = mapped_column(String(120))
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    descuento: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default=CERO_MONEY)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    metodo_pago: Mapped[str] = mapped_column(
        Enum(*METODOS_PAGO, name="metodo_pago"), nullable=False
    )
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_VENTA, name="estado_venta"), nullable=False, server_default="confirmada"
    )
    anulada_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_ventas_anulada_por_usuarios")
    )
    anulada_en: Mapped[datetime | None] = mapped_column(DT6)
    motivo_anulacion: Mapped[str | None] = mapped_column(String(255))
    clave_idempotencia: Mapped[str] = mapped_column(mysql.CHAR(36), nullable=False)
    hash_payload: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("numero", name="uq_ventas_numero"),
        UniqueConstraint("clave_idempotencia", name="uq_ventas_clave_idempotencia"),
        Index("ix_ventas_fecha_estado", "fecha", "estado"),
        Index("ix_ventas_usuario_id_fecha", "usuario_id", "fecha"),
        Index("ix_ventas_anulada_por", "anulada_por"),
        CheckConstraint("subtotal >= 0", name="subtotal_no_negativo"),
        CheckConstraint("descuento >= 0 AND descuento <= subtotal", name="descuento_valido"),
        CheckConstraint("total = subtotal - descuento", name="total_exacto"),
        CheckConstraint(
            "(estado = 'confirmada' AND anulada_en IS NULL AND motivo_anulacion IS NULL) OR "
            "(estado = 'anulada' AND anulada_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name="anulacion_coherente",
        ),
        TABLE_OPTS,
    )


class DetalleVenta(db.Model):
    __tablename__ = "detalle_ventas"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    venta_id: Mapped[int] = mapped_column(
        ID, ForeignKey("ventas.id", name="fk_detalle_ventas_venta_id_ventas"), nullable=False
    )
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_detalle_ventas_variante_id_variantes"),
        nullable=False,
    )
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)
    precio_unitario: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    # Costo al momento de la venta (para calcular márgenes históricos).
    costo_unitario: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)

    __table_args__ = (
        UniqueConstraint("venta_id", "variante_id", name="uq_detalle_ventas_venta_id_variante_id"),
        Index("ix_detalle_ventas_variante_id", "variante_id"),
        CheckConstraint("cantidad > 0", name="cantidad_positiva"),
        CheckConstraint("precio_unitario >= 0", name="precio_no_negativo"),
        CheckConstraint("costo_unitario >= 0", name="costo_no_negativo"),
        CheckConstraint("subtotal = cantidad * precio_unitario", name="subtotal_exacto"),
        TABLE_OPTS,
    )

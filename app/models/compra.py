"""Compras a proveedores. Las compras no se borran; solo pueden pasar a 'anulada'.

``detalle_compras`` es inmutable (triggers). ``compras`` solo admite la transición
confirmada -> anulada (trigger ``trg_compras_bu``).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, DT6, ID, MONEY, TABLE_OPTS
from app.extensions import db

ESTADOS_COMPRA = ("confirmada", "anulada")


class Compra(db.Model):
    __tablename__ = "compras"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    numero: Mapped[int] = mapped_column(mysql.INTEGER(unsigned=True), nullable=False)
    proveedor_id: Mapped[int] = mapped_column(
        ID, ForeignKey("proveedores.id", name="fk_compras_proveedor_id_proveedores"), nullable=False
    )
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_compras_usuario_id_usuarios"), nullable=False
    )
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False)
    nro_comprobante: Mapped[str | None] = mapped_column(String(50))
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_COMPRA, name="estado_compra"),
        nullable=False,
        server_default="confirmada",
    )
    anulada_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_compras_anulada_por_usuarios")
    )
    anulada_en: Mapped[datetime | None] = mapped_column(DT6)
    motivo_anulacion: Mapped[str | None] = mapped_column(String(255))
    notas: Mapped[str | None] = mapped_column(String(500))
    clave_idempotencia: Mapped[str] = mapped_column(mysql.CHAR(36), nullable=False)
    hash_payload: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("numero", name="uq_compras_numero"),
        UniqueConstraint("clave_idempotencia", name="uq_compras_clave_idempotencia"),
        UniqueConstraint(
            "proveedor_id", "nro_comprobante", name="uq_compras_proveedor_id_nro_comprobante"
        ),
        Index("ix_compras_usuario_id_fecha", "usuario_id", "fecha"),
        Index("ix_compras_fecha_estado", "fecha", "estado"),
        Index("ix_compras_anulada_por", "anulada_por"),
        CheckConstraint("total >= 0", name="total_no_negativo"),
        CheckConstraint(
            "(estado = 'confirmada' AND anulada_en IS NULL AND motivo_anulacion IS NULL) OR "
            "(estado = 'anulada' AND anulada_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name="anulacion_coherente",
        ),
        TABLE_OPTS,
    )


class DetalleCompra(db.Model):
    __tablename__ = "detalle_compras"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    compra_id: Mapped[int] = mapped_column(
        ID, ForeignKey("compras.id", name="fk_detalle_compras_compra_id_compras"), nullable=False
    )
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_detalle_compras_variante_id_variantes"),
        nullable=False,
    )
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)
    costo_unitario: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    # Si se cargó por presentación (bulto): cuántos bultos y su factor al momento de la
    # compra. ``cantidad`` y ``costo_unitario`` siguen en unidades base.
    presentacion_id: Mapped[int | None] = mapped_column(
        ID,
        ForeignKey("presentaciones.id", name="fk_detalle_compras_presentacion_id_presentaciones"),
    )
    cantidad_presentacion: Mapped[int | None] = mapped_column(Integer)
    factor: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint(
            "compra_id", "variante_id", name="uq_detalle_compras_compra_id_variante_id"
        ),
        Index("ix_detalle_compras_variante_id", "variante_id"),
        Index("ix_detalle_compras_presentacion_id", "presentacion_id"),
        CheckConstraint(
            "(presentacion_id IS NULL AND cantidad_presentacion IS NULL AND factor IS NULL) OR "
            "(presentacion_id IS NOT NULL AND cantidad_presentacion > 0 AND factor >= 2 "
            "AND cantidad = cantidad_presentacion * factor)",
            name="presentacion_coherente",
        ),
        CheckConstraint("cantidad > 0", name="cantidad_positiva"),
        CheckConstraint("costo_unitario >= 0", name="costo_no_negativo"),
        CheckConstraint("subtotal = cantidad * costo_unitario", name="subtotal_exacto"),
        TABLE_OPTS,
    )

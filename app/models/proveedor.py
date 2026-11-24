from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, AHORA_ON_UPDATE, DT6, ID, TABLE_OPTS, VERDADERO
from app.extensions import db


class Proveedor(db.Model):
    __tablename__ = "proveedores"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre_comercial: Mapped[str] = mapped_column(String(160), nullable=False)
    razon_social: Mapped[str | None] = mapped_column(String(160))
    # CUIT opcional, 11 dígitos sin guiones (el dígito verificador se valida en la app).
    cuit: Mapped[str | None] = mapped_column(mysql.CHAR(11))
    telefono: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(190))
    direccion: Mapped[str | None] = mapped_column(String(255))
    notas: Mapped[str | None] = mapped_column(Text)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("cuit", name="uq_proveedores_cuit"),
        Index("ix_proveedores_nombre_comercial", "nombre_comercial"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre_comercial)) > 0", name="nombre_no_vacio"),
        CheckConstraint("cuit IS NULL OR cuit REGEXP '^[0-9]{11}$'", name="cuit_formato"),
        TABLE_OPTS,
    )


class ProductoProveedor(db.Model):
    __tablename__ = "producto_proveedor"

    producto_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("productos.id", name="fk_producto_proveedor_producto_id_productos"),
        primary_key=True,
    )
    proveedor_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("proveedores.id", name="fk_producto_proveedor_proveedor_id_proveedores"),
        primary_key=True,
    )
    codigo_proveedor: Mapped[str | None] = mapped_column(String(64))
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        Index("ix_producto_proveedor_proveedor_id", "proveedor_id"),
        TABLE_OPTS,
    )

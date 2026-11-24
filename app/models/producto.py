"""Productos y variantes.

Todo producto tiene al menos una variante (la "única" si no maneja variantes).
SKU, precios y stock viven en la variante.

``variantes.stock_actual`` NO se escribe desde la aplicación: lo actualiza el trigger
``trg_movimientos_stock_ai`` al insertar un movimiento. Cualquier otra modificación
del stock es rechazada por ``trg_variantes_bu`` (ver migración 0001).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import (
    AHORA,
    AHORA_ON_UPDATE,
    CERO,
    DT6,
    ID,
    MONEY,
    TABLE_OPTS,
    VERDADERO,
)
from app.extensions import db


class Producto(db.Model):
    __tablename__ = "productos"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    categoria_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("categorias.id", name="fk_productos_categoria_id_categorias")
    )
    imagen_path: Mapped[str | None] = mapped_column(String(255))
    tiene_variantes: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=CERO)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        Index("ix_productos_nombre", "nombre"),
        Index("ix_productos_categoria_id_activo", "categoria_id", "activo"),
        Index("ft_productos_nombre_descripcion", "nombre", "descripcion", mysql_prefix="FULLTEXT"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        TABLE_OPTS,
    )


class Variante(db.Model):
    __tablename__ = "variantes"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    producto_id: Mapped[int] = mapped_column(
        ID, ForeignKey("productos.id", name="fk_variantes_producto_id_productos"), nullable=False
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    codigo_barras: Mapped[str | None] = mapped_column(String(64))
    # Atributos libres: {"talle": "M", "color": "Negro", "modelo": "..."}
    atributos: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    precio_compra: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    precio_venta: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    stock_actual: Mapped[int] = mapped_column(Integer, nullable=False, server_default=CERO)
    stock_minimo: Mapped[int] = mapped_column(Integer, nullable=False, server_default=CERO)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("sku", name="uq_variantes_sku"),
        UniqueConstraint("codigo_barras", name="uq_variantes_codigo_barras"),
        Index("ix_variantes_producto_id_activo", "producto_id", "activo"),
        Index("ix_variantes_activo_stock_actual", "activo", "stock_actual"),
        CheckConstraint("CHAR_LENGTH(TRIM(sku)) > 0", name="sku_no_vacio"),
        CheckConstraint("precio_compra >= 0", name="precio_compra_no_negativo"),
        CheckConstraint("precio_venta >= 0", name="precio_venta_no_negativo"),
        CheckConstraint("stock_actual >= 0", name="stock_no_negativo"),
        CheckConstraint("stock_minimo >= 0", name="stock_minimo_no_negativo"),
        CheckConstraint(
            "atributos IS NULL OR JSON_TYPE(atributos) = 'OBJECT'", name="atributos_objeto"
        ),
        TABLE_OPTS,
    )

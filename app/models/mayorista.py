"""Operativa mayorista (migración 0003): clientes, listas de precios con escalas,
presentaciones (bultos), pedidos/presupuestos con reserva y cuenta corriente.

Principios:
- El stock sigue en UNIDADES BASE (enteros) y ``stock_actual = Σ movimientos``. Una
  presentación ("Caja x12") es solo una forma de cargar cantidades: factor entero >= 2.
- Un pedido NO genera movimientos de stock. Si está ``reservado``, sus cantidades se
  restan del disponible para vender (cálculo, no movimiento) hasta convertirlo o cancelarlo.
- La cuenta corriente no toca el stock: las ventas a ``cuenta_corriente`` quedan con saldo
  pendiente y los cobros se imputan a ellas. Cobros e imputaciones no se borran; un cobro
  solo se anula (triggers de la migración 0003).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, AHORA_ON_UPDATE, DT6, ID, MONEY, TABLE_OPTS, VERDADERO
from app.extensions import db

CONDICIONES_CLIENTE = ("contado", "cuenta_corriente")
ESTADOS_PEDIDO = ("abierto", "reservado", "convertido", "cancelado")
ESTADOS_COBRO = ("confirmado", "anulado")
METODOS_COBRO = ("efectivo", "debito", "credito", "transferencia", "otro")
FACTOR_MAXIMO = 100_000


class ListaPrecios(db.Model):
    __tablename__ = "listas_precios"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(80), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("nombre", name="uq_listas_precios_nombre"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        TABLE_OPTS,
    )


class PrecioLista(db.Model):
    """Escala de precio: desde ``cantidad_minima`` unidades base, cada unidad vale ``precio``."""

    __tablename__ = "precios_lista"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    lista_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("listas_precios.id", name="fk_precios_lista_lista_id_listas_precios"),
        nullable=False,
    )
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_precios_lista_variante_id_variantes"),
        nullable=False,
    )
    cantidad_minima: Mapped[int] = mapped_column(Integer, nullable=False)
    precio: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    actualizado_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_precios_lista_actualizado_por_usuarios")
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint(
            "lista_id", "variante_id", "cantidad_minima", name="uq_precios_lista_escala"
        ),
        Index("ix_precios_lista_variante_id", "variante_id"),
        Index("ix_precios_lista_actualizado_por", "actualizado_por"),
        CheckConstraint("cantidad_minima >= 1", name="cantidad_minima_positiva"),
        CheckConstraint("precio >= 0", name="precio_no_negativo"),
        TABLE_OPTS,
    )


class Presentacion(db.Model):
    """Bulto o envase: ``factor`` unidades base (entero). Ej.: "Caja x12" -> factor 12."""

    __tablename__ = "presentaciones"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_presentaciones_variante_id_variantes"),
        nullable=False,
    )
    nombre: Mapped[str] = mapped_column(String(60), nullable=False)
    factor: Mapped[int] = mapped_column(Integer, nullable=False)
    codigo_barras: Mapped[str | None] = mapped_column(String(64))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("variante_id", "nombre", name="uq_presentaciones_variante_id_nombre"),
        UniqueConstraint("codigo_barras", name="uq_presentaciones_codigo_barras"),
        CheckConstraint(f"factor >= 2 AND factor <= {FACTOR_MAXIMO}", name="factor_valido"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        TABLE_OPTS,
    )


class Cliente(db.Model):
    __tablename__ = "clientes"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    razon_social: Mapped[str | None] = mapped_column(String(160))
    cuit: Mapped[str | None] = mapped_column(mysql.CHAR(11))
    telefono: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(190))
    direccion: Mapped[str | None] = mapped_column(String(255))
    condicion: Mapped[str] = mapped_column(
        Enum(*CONDICIONES_CLIENTE, name="condicion_cliente"),
        nullable=False,
        server_default="contado",
    )
    limite_credito: Mapped[Decimal | None] = mapped_column(MONEY)
    lista_precio_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("listas_precios.id", name="fk_clientes_lista_precio_id_listas_precios")
    )
    notas: Mapped[str | None] = mapped_column(String(2000))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("cuit", name="uq_clientes_cuit"),
        Index("ix_clientes_nombre", "nombre"),
        Index("ix_clientes_lista_precio_id", "lista_precio_id"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        CheckConstraint("cuit IS NULL OR cuit REGEXP '^[0-9]{11}$'", name="cuit_formato"),
        CheckConstraint("limite_credito IS NULL OR limite_credito >= 0", name="limite_no_negativo"),
        TABLE_OPTS,
    )


class Pedido(db.Model):
    """Presupuesto / pedido de venta. Nunca mueve stock por sí mismo."""

    __tablename__ = "pedidos"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    numero: Mapped[int] = mapped_column(mysql.INTEGER(unsigned=True), nullable=False)
    cliente_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("clientes.id", name="fk_pedidos_cliente_id_clientes")
    )
    lista_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("listas_precios.id", name="fk_pedidos_lista_id_listas_precios")
    )
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_pedidos_usuario_id_usuarios"), nullable=False
    )
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False)
    valido_hasta: Mapped[date | None] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_PEDIDO, name="estado_pedido"), nullable=False, server_default="abierto"
    )
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    notas: Mapped[str | None] = mapped_column(String(500))
    venta_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("ventas.id", name="fk_pedidos_venta_id_ventas")
    )
    cancelado_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_pedidos_cancelado_por_usuarios")
    )
    cancelado_en: Mapped[datetime | None] = mapped_column(DT6)
    motivo_cancelacion: Mapped[str | None] = mapped_column(String(255))
    clave_idempotencia: Mapped[str] = mapped_column(mysql.CHAR(36), nullable=False)
    hash_payload: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("numero", name="uq_pedidos_numero"),
        UniqueConstraint("clave_idempotencia", name="uq_pedidos_clave_idempotencia"),
        UniqueConstraint("venta_id", name="uq_pedidos_venta_id"),
        Index("ix_pedidos_estado_fecha", "estado", "fecha"),
        Index("ix_pedidos_cliente_id", "cliente_id"),
        Index("ix_pedidos_lista_id", "lista_id"),
        Index("ix_pedidos_usuario_id", "usuario_id"),
        Index("ix_pedidos_cancelado_por", "cancelado_por"),
        CheckConstraint("subtotal >= 0", name="subtotal_no_negativo"),
        CheckConstraint(
            "(estado = 'convertido') = (venta_id IS NOT NULL)", name="conversion_coherente"
        ),
        CheckConstraint(
            "(estado = 'cancelado') = "
            "(cancelado_en IS NOT NULL AND motivo_cancelacion IS NOT NULL)",
            name="cancelacion_coherente",
        ),
        TABLE_OPTS,
    )


class DetallePedido(db.Model):
    __tablename__ = "detalle_pedidos"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    pedido_id: Mapped[int] = mapped_column(
        ID, ForeignKey("pedidos.id", name="fk_detalle_pedidos_pedido_id_pedidos"), nullable=False
    )
    variante_id: Mapped[int] = mapped_column(
        ID,
        ForeignKey("variantes.id", name="fk_detalle_pedidos_variante_id_variantes"),
        nullable=False,
    )
    presentacion_id: Mapped[int | None] = mapped_column(
        ID,
        ForeignKey("presentaciones.id", name="fk_detalle_pedidos_presentacion_id_presentaciones"),
    )
    cantidad_presentacion: Mapped[int | None] = mapped_column(Integer)
    factor: Mapped[int | None] = mapped_column(Integer)
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)
    precio_unitario: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "pedido_id", "variante_id", name="uq_detalle_pedidos_pedido_id_variante_id"
        ),
        Index("ix_detalle_pedidos_variante_id", "variante_id"),
        Index("ix_detalle_pedidos_presentacion_id", "presentacion_id"),
        CheckConstraint("cantidad > 0", name="cantidad_positiva"),
        CheckConstraint("precio_unitario >= 0", name="precio_no_negativo"),
        CheckConstraint("subtotal = cantidad * precio_unitario", name="subtotal_exacto"),
        CheckConstraint(
            "(presentacion_id IS NULL AND cantidad_presentacion IS NULL AND factor IS NULL) OR "
            "(presentacion_id IS NOT NULL AND cantidad_presentacion > 0 AND factor >= 2 "
            "AND cantidad = cantidad_presentacion * factor)",
            name="presentacion_coherente",
        ),
        TABLE_OPTS,
    )


class Cobro(db.Model):
    """Pago de un cliente de cuenta corriente. Solo se anula, nunca se borra."""

    __tablename__ = "cobros"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    numero: Mapped[int] = mapped_column(mysql.INTEGER(unsigned=True), nullable=False)
    cliente_id: Mapped[int] = mapped_column(
        ID, ForeignKey("clientes.id", name="fk_cobros_cliente_id_clientes"), nullable=False
    )
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_cobros_usuario_id_usuarios"), nullable=False
    )
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False)
    importe: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    metodo_pago: Mapped[str] = mapped_column(
        Enum(*METODOS_COBRO, name="metodo_cobro"), nullable=False
    )
    referencia: Mapped[str | None] = mapped_column(String(80))
    notas: Mapped[str | None] = mapped_column(String(500))
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_COBRO, name="estado_cobro"), nullable=False, server_default="confirmado"
    )
    anulado_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_cobros_anulado_por_usuarios")
    )
    anulado_en: Mapped[datetime | None] = mapped_column(DT6)
    motivo_anulacion: Mapped[str | None] = mapped_column(String(255))
    clave_idempotencia: Mapped[str] = mapped_column(mysql.CHAR(36), nullable=False)
    hash_payload: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        UniqueConstraint("numero", name="uq_cobros_numero"),
        UniqueConstraint("clave_idempotencia", name="uq_cobros_clave_idempotencia"),
        Index("ix_cobros_cliente_id_fecha", "cliente_id", "fecha"),
        Index("ix_cobros_usuario_id", "usuario_id"),
        Index("ix_cobros_anulado_por", "anulado_por"),
        CheckConstraint("importe > 0", name="importe_positivo"),
        CheckConstraint(
            "(estado = 'confirmado' AND anulado_en IS NULL AND motivo_anulacion IS NULL) OR "
            "(estado = 'anulado' AND anulado_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name="anulacion_coherente",
        ),
        TABLE_OPTS,
    )


class Imputacion(db.Model):
    """Parte de un cobro aplicada a una venta en cuenta corriente (inmutable)."""

    __tablename__ = "imputaciones"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    cobro_id: Mapped[int] = mapped_column(
        ID, ForeignKey("cobros.id", name="fk_imputaciones_cobro_id_cobros"), nullable=False
    )
    venta_id: Mapped[int] = mapped_column(
        ID, ForeignKey("ventas.id", name="fk_imputaciones_venta_id_ventas"), nullable=False
    )
    importe: Mapped[Decimal] = mapped_column(MONEY, nullable=False)

    __table_args__ = (
        UniqueConstraint("cobro_id", "venta_id", name="uq_imputaciones_cobro_id_venta_id"),
        Index("ix_imputaciones_venta_id", "venta_id"),
        CheckConstraint("importe > 0", name="importe_positivo"),
        TABLE_OPTS,
    )

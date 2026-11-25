"""Operativa mayorista: clientes, listas de precios con escalas, presentaciones (bultos),
pedidos/presupuestos con reserva y cuenta corriente (cobros e imputaciones).

Revision ID: 0003
Revises: 0002

ARCHIVO CONGELADO: no modificar una vez aplicado en una instalación.
Tablas nuevas: actualizar también sql/grants_app.sql.template (lo verifica un test).

Solo AGREGA estructura: las tablas existentes ganan columnas opcionales (NULL) y CHECK
que las filas actuales ya cumplen. No reescribe datos ni mueve stock.

Integridad en la base (además de la aplicación):
- ``detalle_pedidos`` e ``imputaciones``: inmutables (sin UPDATE ni DELETE).
- ``cobros``: sin DELETE; única modificación permitida, confirmado -> anulado.
- ``pedidos``: sin DELETE; un pedido convertido o cancelado ya no cambia, y sus datos
  (cliente, lista, importes, numeración) son inmutables.
- ``trg_ventas_bu`` se recrea para que ``cliente_id`` y ``lista_id`` también sean inmutables.
- CHECK: una venta a cuenta corriente exige cliente; en detalles cargados por presentación,
  ``cantidad = cantidad_presentacion * factor`` (unidades base exactas, sin redondeos).

Volver atrás solo es posible si todavía no se usó nada de esto (se verifica y se informa).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _signal(mensaje: str) -> str:
    if len(mensaje) > 128:  # límite de MESSAGE_TEXT en MySQL
        raise ValueError(f"Mensaje de SIGNAL demasiado largo: {mensaje}")
    return f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{mensaje}'"


PRESENTACION_COHERENTE = (
    "(presentacion_id IS NULL AND cantidad_presentacion IS NULL AND factor IS NULL) OR "
    "(presentacion_id IS NOT NULL AND cantidad_presentacion > 0 AND factor >= 2 "
    "AND cantidad = cantidad_presentacion * factor)"
)

_VENTAS_INMUTABLES_0001 = """NEW.id <=> OLD.id AND NEW.numero <=> OLD.numero AND NEW.usuario_id <=> OLD.usuario_id
          AND NEW.fecha <=> OLD.fecha AND NEW.cliente_nombre <=> OLD.cliente_nombre
          AND NEW.subtotal <=> OLD.subtotal AND NEW.descuento <=> OLD.descuento
          AND NEW.total <=> OLD.total AND NEW.metodo_pago <=> OLD.metodo_pago
          AND NEW.clave_idempotencia <=> OLD.clave_idempotencia
          AND NEW.hash_payload <=> OLD.hash_payload AND NEW.creado_en <=> OLD.creado_en"""


def _trigger_ventas(inmutables: str) -> str:
    return f"""CREATE TRIGGER trg_ventas_bu BEFORE UPDATE ON ventas FOR EACH ROW
BEGIN
  IF OLD.estado = 'anulada' THEN
    {_signal("VENTA_ANULADA: una venta anulada no puede modificarse")};
  END IF;
  IF NOT ({inmutables}) THEN
    {_signal("VENTA_INMUTABLE: solo se permite anular la venta")};
  END IF;
  IF NEW.estado <> 'anulada' OR NEW.anulada_por IS NULL OR NEW.anulada_en IS NULL
     OR NEW.motivo_anulacion IS NULL THEN
    {_signal("ANULACION_INCOMPLETA: se requiere usuario, fecha y motivo de anulacion")};
  END IF;
END"""


TRIGGERS: list[tuple[str, str]] = []
for _tabla in ("detalle_pedidos", "imputaciones"):
    TRIGGERS += [
        (
            f"trg_{_tabla}_bu",
            f"CREATE TRIGGER trg_{_tabla}_bu BEFORE UPDATE ON {_tabla} FOR EACH ROW "
            + _signal(f"INMUTABLE: los registros de {_tabla} no pueden modificarse"),
        ),
        (
            f"trg_{_tabla}_bd",
            f"CREATE TRIGGER trg_{_tabla}_bd BEFORE DELETE ON {_tabla} FOR EACH ROW "
            + _signal(f"INMUTABLE: los registros de {_tabla} no pueden eliminarse"),
        ),
    ]
for _tabla, _como in (("pedidos", "se cancelan"), ("cobros", "se anulan")):
    TRIGGERS.append(
        (
            f"trg_{_tabla}_bd",
            f"CREATE TRIGGER trg_{_tabla}_bd BEFORE DELETE ON {_tabla} FOR EACH ROW "
            + _signal(f"SIN_BORRADO: los registros de {_tabla} {_como}, no se eliminan"),
        )
    )
TRIGGERS += [
    (
        "trg_cobros_bu",
        f"""CREATE TRIGGER trg_cobros_bu BEFORE UPDATE ON cobros FOR EACH ROW
BEGIN
  IF OLD.estado = 'anulado' THEN
    {_signal("COBRO_ANULADO: un cobro anulado no puede modificarse")};
  END IF;
  IF NOT (NEW.id <=> OLD.id AND NEW.numero <=> OLD.numero AND NEW.cliente_id <=> OLD.cliente_id
          AND NEW.usuario_id <=> OLD.usuario_id AND NEW.fecha <=> OLD.fecha
          AND NEW.importe <=> OLD.importe AND NEW.metodo_pago <=> OLD.metodo_pago
          AND NEW.referencia <=> OLD.referencia AND NEW.notas <=> OLD.notas
          AND NEW.clave_idempotencia <=> OLD.clave_idempotencia
          AND NEW.hash_payload <=> OLD.hash_payload AND NEW.creado_en <=> OLD.creado_en) THEN
    {_signal("COBRO_INMUTABLE: solo se permite anular el cobro")};
  END IF;
  IF NEW.estado <> 'anulado' OR NEW.anulado_por IS NULL OR NEW.anulado_en IS NULL
     OR NEW.motivo_anulacion IS NULL THEN
    {_signal("ANULACION_INCOMPLETA: se requiere usuario, fecha y motivo de anulacion")};
  END IF;
END""",
    ),
    (
        "trg_pedidos_bu",
        f"""CREATE TRIGGER trg_pedidos_bu BEFORE UPDATE ON pedidos FOR EACH ROW
BEGIN
  IF OLD.estado IN ('convertido', 'cancelado') THEN
    {_signal("PEDIDO_CERRADO: un pedido convertido o cancelado no puede modificarse")};
  END IF;
  IF NOT (NEW.id <=> OLD.id AND NEW.numero <=> OLD.numero AND NEW.cliente_id <=> OLD.cliente_id
          AND NEW.lista_id <=> OLD.lista_id AND NEW.usuario_id <=> OLD.usuario_id
          AND NEW.fecha <=> OLD.fecha AND NEW.valido_hasta <=> OLD.valido_hasta
          AND NEW.subtotal <=> OLD.subtotal AND NEW.notas <=> OLD.notas
          AND NEW.clave_idempotencia <=> OLD.clave_idempotencia
          AND NEW.hash_payload <=> OLD.hash_payload AND NEW.creado_en <=> OLD.creado_en) THEN
    {_signal("PEDIDO_INMUTABLE: solo cambia su estado (reservar, liberar, convertir, cancelar)")};
  END IF;
END""",
    ),
]

CHECKS_NUEVOS = [
    ("presentacion_coherente", "detalle_ventas", PRESENTACION_COHERENTE),
    ("presentacion_coherente", "detalle_compras", PRESENTACION_COHERENTE),
    (
        "cuenta_corriente_con_cliente",
        "ventas",
        "metodo_pago <> 'cuenta_corriente' OR cliente_id IS NOT NULL",
    ),
]


def upgrade() -> None:
    op.create_table(
        "listas_precios",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("nombre", sa.String(length=80), nullable=False),
        sa.Column("descripcion", sa.String(length=255), nullable=True),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "actualizado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_listas_precios_nombre_no_vacio")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_listas_precios")),
        sa.UniqueConstraint("nombre", name="uq_listas_precios_nombre"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "clientes",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("nombre", sa.String(length=160), nullable=False),
        sa.Column("razon_social", sa.String(length=160), nullable=True),
        sa.Column("cuit", mysql.CHAR(length=11), nullable=True),
        sa.Column("telefono", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=190), nullable=True),
        sa.Column("direccion", sa.String(length=255), nullable=True),
        sa.Column(
            "condicion",
            sa.Enum("contado", "cuenta_corriente", name="condicion_cliente"),
            server_default="contado",
            nullable=False,
        ),
        sa.Column("limite_credito", mysql.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("lista_precio_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("notas", sa.String(length=2000), nullable=True),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "actualizado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "cuit IS NULL OR cuit REGEXP '^[0-9]{11}$'", name=op.f("ck_clientes_cuit_formato")
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_clientes_nombre_no_vacio")
        ),
        sa.CheckConstraint(
            "limite_credito IS NULL OR limite_credito >= 0",
            name=op.f("ck_clientes_limite_no_negativo"),
        ),
        sa.ForeignKeyConstraint(
            ["lista_precio_id"],
            ["listas_precios.id"],
            name="fk_clientes_lista_precio_id_listas_precios",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clientes")),
        sa.UniqueConstraint("cuit", name="uq_clientes_cuit"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_clientes_lista_precio_id", "clientes", ["lista_precio_id"], unique=False)
    op.create_index("ix_clientes_nombre", "clientes", ["nombre"], unique=False)
    op.create_table(
        "cobros",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("numero", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("cliente_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("fecha", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("importe", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column(
            "metodo_pago",
            sa.Enum("efectivo", "debito", "credito", "transferencia", "otro", name="metodo_cobro"),
            nullable=False,
        ),
        sa.Column("referencia", sa.String(length=80), nullable=True),
        sa.Column("notas", sa.String(length=500), nullable=True),
        sa.Column(
            "estado",
            sa.Enum("confirmado", "anulado", name="estado_cobro"),
            server_default="confirmado",
            nullable=False,
        ),
        sa.Column("anulado_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("anulado_en", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("motivo_anulacion", sa.String(length=255), nullable=True),
        sa.Column("clave_idempotencia", mysql.CHAR(length=36), nullable=False),
        sa.Column("hash_payload", mysql.CHAR(length=64), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(estado = 'confirmado' AND anulado_en IS NULL AND motivo_anulacion IS NULL) OR (estado = 'anulado' AND anulado_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name=op.f("ck_cobros_anulacion_coherente"),
        ),
        sa.CheckConstraint("importe > 0", name=op.f("ck_cobros_importe_positivo")),
        sa.ForeignKeyConstraint(
            ["anulado_por"], ["usuarios.id"], name="fk_cobros_anulado_por_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"], ["clientes.id"], name="fk_cobros_cliente_id_clientes"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_cobros_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cobros")),
        sa.UniqueConstraint("clave_idempotencia", name="uq_cobros_clave_idempotencia"),
        sa.UniqueConstraint("numero", name="uq_cobros_numero"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_cobros_anulado_por", "cobros", ["anulado_por"], unique=False)
    op.create_index("ix_cobros_cliente_id_fecha", "cobros", ["cliente_id", "fecha"], unique=False)
    op.create_index("ix_cobros_usuario_id", "cobros", ["usuario_id"], unique=False)
    op.create_table(
        "imputaciones",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("cobro_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("venta_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("importe", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.CheckConstraint("importe > 0", name=op.f("ck_imputaciones_importe_positivo")),
        sa.ForeignKeyConstraint(
            ["cobro_id"], ["cobros.id"], name="fk_imputaciones_cobro_id_cobros"
        ),
        sa.ForeignKeyConstraint(
            ["venta_id"], ["ventas.id"], name="fk_imputaciones_venta_id_ventas"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imputaciones")),
        sa.UniqueConstraint("cobro_id", "venta_id", name="uq_imputaciones_cobro_id_venta_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_imputaciones_venta_id", "imputaciones", ["venta_id"], unique=False)
    op.create_table(
        "pedidos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("numero", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("cliente_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("lista_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("fecha", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("valido_hasta", sa.Date(), nullable=True),
        sa.Column(
            "estado",
            sa.Enum("abierto", "reservado", "convertido", "cancelado", name="estado_pedido"),
            server_default="abierto",
            nullable=False,
        ),
        sa.Column("subtotal", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("notas", sa.String(length=500), nullable=True),
        sa.Column("venta_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("cancelado_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("cancelado_en", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("motivo_cancelacion", sa.String(length=255), nullable=True),
        sa.Column("clave_idempotencia", mysql.CHAR(length=36), nullable=False),
        sa.Column("hash_payload", mysql.CHAR(length=64), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(estado = 'cancelado') = (cancelado_en IS NOT NULL AND motivo_cancelacion IS NOT NULL)",
            name=op.f("ck_pedidos_cancelacion_coherente"),
        ),
        sa.CheckConstraint(
            "(estado = 'convertido') = (venta_id IS NOT NULL)",
            name=op.f("ck_pedidos_conversion_coherente"),
        ),
        sa.CheckConstraint("subtotal >= 0", name=op.f("ck_pedidos_subtotal_no_negativo")),
        sa.ForeignKeyConstraint(
            ["cancelado_por"], ["usuarios.id"], name="fk_pedidos_cancelado_por_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"], ["clientes.id"], name="fk_pedidos_cliente_id_clientes"
        ),
        sa.ForeignKeyConstraint(
            ["lista_id"], ["listas_precios.id"], name="fk_pedidos_lista_id_listas_precios"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_pedidos_usuario_id_usuarios"
        ),
        sa.ForeignKeyConstraint(["venta_id"], ["ventas.id"], name="fk_pedidos_venta_id_ventas"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedidos")),
        sa.UniqueConstraint("clave_idempotencia", name="uq_pedidos_clave_idempotencia"),
        sa.UniqueConstraint("numero", name="uq_pedidos_numero"),
        sa.UniqueConstraint("venta_id", name="uq_pedidos_venta_id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_pedidos_cancelado_por", "pedidos", ["cancelado_por"], unique=False)
    op.create_index("ix_pedidos_cliente_id", "pedidos", ["cliente_id"], unique=False)
    op.create_index("ix_pedidos_estado_fecha", "pedidos", ["estado", "fecha"], unique=False)
    op.create_index("ix_pedidos_lista_id", "pedidos", ["lista_id"], unique=False)
    op.create_index("ix_pedidos_usuario_id", "pedidos", ["usuario_id"], unique=False)
    op.create_table(
        "precios_lista",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("lista_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("cantidad_minima", sa.Integer(), nullable=False),
        sa.Column("precio", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("actualizado_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "actualizado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "cantidad_minima >= 1", name=op.f("ck_precios_lista_cantidad_minima_positiva")
        ),
        sa.CheckConstraint("precio >= 0", name=op.f("ck_precios_lista_precio_no_negativo")),
        sa.ForeignKeyConstraint(
            ["actualizado_por"], ["usuarios.id"], name="fk_precios_lista_actualizado_por_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["lista_id"], ["listas_precios.id"], name="fk_precios_lista_lista_id_listas_precios"
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_precios_lista_variante_id_variantes"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_precios_lista")),
        sa.UniqueConstraint(
            "lista_id", "variante_id", "cantidad_minima", name="uq_precios_lista_escala"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_precios_lista_actualizado_por", "precios_lista", ["actualizado_por"], unique=False
    )
    op.create_index("ix_precios_lista_variante_id", "precios_lista", ["variante_id"], unique=False)
    op.create_table(
        "presentaciones",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("nombre", sa.String(length=60), nullable=False),
        sa.Column("factor", sa.Integer(), nullable=False),
        sa.Column("codigo_barras", sa.String(length=64), nullable=True),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_presentaciones_nombre_no_vacio")
        ),
        sa.CheckConstraint(
            "factor >= 2 AND factor <= 100000", name=op.f("ck_presentaciones_factor_valido")
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_presentaciones_variante_id_variantes"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_presentaciones")),
        sa.UniqueConstraint("codigo_barras", name="uq_presentaciones_codigo_barras"),
        sa.UniqueConstraint("variante_id", "nombre", name="uq_presentaciones_variante_id_nombre"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "detalle_pedidos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("pedido_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("presentacion_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("cantidad_presentacion", sa.Integer(), nullable=True),
        sa.Column("factor", sa.Integer(), nullable=True),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("precio_unitario", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("subtotal", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.CheckConstraint(
            "(presentacion_id IS NULL AND cantidad_presentacion IS NULL AND factor IS NULL) OR (presentacion_id IS NOT NULL AND cantidad_presentacion > 0 AND factor >= 2 AND cantidad = cantidad_presentacion * factor)",
            name=op.f("ck_detalle_pedidos_presentacion_coherente"),
        ),
        sa.CheckConstraint("cantidad > 0", name=op.f("ck_detalle_pedidos_cantidad_positiva")),
        sa.CheckConstraint(
            "precio_unitario >= 0", name=op.f("ck_detalle_pedidos_precio_no_negativo")
        ),
        sa.CheckConstraint(
            "subtotal = cantidad * precio_unitario", name=op.f("ck_detalle_pedidos_subtotal_exacto")
        ),
        sa.ForeignKeyConstraint(
            ["pedido_id"], ["pedidos.id"], name="fk_detalle_pedidos_pedido_id_pedidos"
        ),
        sa.ForeignKeyConstraint(
            ["presentacion_id"],
            ["presentaciones.id"],
            name="fk_detalle_pedidos_presentacion_id_presentaciones",
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_detalle_pedidos_variante_id_variantes"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detalle_pedidos")),
        sa.UniqueConstraint(
            "pedido_id", "variante_id", name="uq_detalle_pedidos_pedido_id_variante_id"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_detalle_pedidos_presentacion_id", "detalle_pedidos", ["presentacion_id"], unique=False
    )
    op.create_index(
        "ix_detalle_pedidos_variante_id", "detalle_pedidos", ["variante_id"], unique=False
    )
    op.add_column(
        "detalle_compras", sa.Column("presentacion_id", mysql.BIGINT(unsigned=True), nullable=True)
    )
    op.add_column(
        "detalle_compras", sa.Column("cantidad_presentacion", sa.Integer(), nullable=True)
    )
    op.add_column("detalle_compras", sa.Column("factor", sa.Integer(), nullable=True))
    op.create_index(
        "ix_detalle_compras_presentacion_id", "detalle_compras", ["presentacion_id"], unique=False
    )
    op.create_foreign_key(
        "fk_detalle_compras_presentacion_id_presentaciones",
        "detalle_compras",
        "presentaciones",
        ["presentacion_id"],
        ["id"],
    )
    op.add_column(
        "detalle_ventas", sa.Column("presentacion_id", mysql.BIGINT(unsigned=True), nullable=True)
    )
    op.add_column("detalle_ventas", sa.Column("cantidad_presentacion", sa.Integer(), nullable=True))
    op.add_column("detalle_ventas", sa.Column("factor", sa.Integer(), nullable=True))
    op.create_index(
        "ix_detalle_ventas_presentacion_id", "detalle_ventas", ["presentacion_id"], unique=False
    )
    op.create_foreign_key(
        "fk_detalle_ventas_presentacion_id_presentaciones",
        "detalle_ventas",
        "presentaciones",
        ["presentacion_id"],
        ["id"],
    )
    op.add_column("ventas", sa.Column("cliente_id", mysql.BIGINT(unsigned=True), nullable=True))
    op.add_column("ventas", sa.Column("lista_id", mysql.BIGINT(unsigned=True), nullable=True))
    op.alter_column(
        "ventas",
        "metodo_pago",
        existing_type=mysql.ENUM("efectivo", "debito", "credito", "transferencia", "otro"),
        type_=sa.Enum(
            "efectivo",
            "debito",
            "credito",
            "transferencia",
            "otro",
            "cuenta_corriente",
            name="metodo_pago",
        ),
        existing_nullable=False,
    )
    op.create_index("ix_ventas_cliente_id_fecha", "ventas", ["cliente_id", "fecha"], unique=False)
    op.create_index("ix_ventas_lista_id", "ventas", ["lista_id"], unique=False)
    op.create_foreign_key(
        "fk_ventas_cliente_id_clientes", "ventas", "clientes", ["cliente_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_ventas_lista_id_listas_precios", "ventas", "listas_precios", ["lista_id"], ["id"]
    )
    for nombre, tabla, condicion in CHECKS_NUEVOS:
        op.create_check_constraint(op.f(f"ck_{tabla}_{nombre}"), tabla, condicion)

    secuencias = sa.table(
        "secuencias", sa.column("nombre", sa.String), sa.column("ultimo_valor", sa.BigInteger)
    )
    op.bulk_insert(
        secuencias,
        [{"nombre": "pedido", "ultimo_valor": 0}, {"nombre": "cobro", "ultimo_valor": 0}],
    )

    op.execute("DROP TRIGGER IF EXISTS trg_ventas_bu")
    op.execute(
        _trigger_ventas(
            _VENTAS_INMUTABLES_0001
            + "\n          AND NEW.cliente_id <=> OLD.cliente_id AND NEW.lista_id <=> OLD.lista_id"
        )
    )
    for _nombre, sql in TRIGGERS:
        op.execute(sql)


def downgrade() -> None:
    """Solo si no se usó la operativa mayorista: nunca se pierden datos en silencio."""
    conexion = op.get_bind()
    en_uso = conexion.execute(
        sa.text(
            "SELECT (SELECT COUNT(*) FROM clientes) + (SELECT COUNT(*) FROM listas_precios)"
            " + (SELECT COUNT(*) FROM presentaciones) + (SELECT COUNT(*) FROM pedidos)"
            " + (SELECT COUNT(*) FROM cobros)"
            " + (SELECT COUNT(*) FROM ventas WHERE metodo_pago = 'cuenta_corriente')"
        )
    ).scalar()
    if en_uso:
        raise RuntimeError(
            f"La operativa mayorista ya tiene {en_uso} registro(s) (clientes, listas, "
            "presentaciones, pedidos o cobros): no se puede volver a la versión 0002 sin "
            "perder datos. Restaurá un respaldo anterior si realmente necesitás volver."
        )
    for nombre, _sql in reversed(TRIGGERS):
        op.execute(f"DROP TRIGGER IF EXISTS {nombre}")
    op.execute("DROP TRIGGER IF EXISTS trg_ventas_bu")
    op.execute(_trigger_ventas(_VENTAS_INMUTABLES_0001))
    op.execute("DELETE FROM secuencias WHERE nombre IN ('pedido', 'cobro')")
    for nombre, tabla, _condicion in CHECKS_NUEVOS:
        op.drop_constraint(op.f(f"ck_{tabla}_{nombre}"), tabla, type_="check")
    op.drop_constraint("fk_ventas_lista_id_listas_precios", "ventas", type_="foreignkey")
    op.drop_constraint("fk_ventas_cliente_id_clientes", "ventas", type_="foreignkey")
    op.drop_index("ix_ventas_lista_id", table_name="ventas")
    op.drop_index("ix_ventas_cliente_id_fecha", table_name="ventas")
    op.alter_column(
        "ventas",
        "metodo_pago",
        existing_type=sa.Enum(
            "efectivo",
            "debito",
            "credito",
            "transferencia",
            "otro",
            "cuenta_corriente",
            name="metodo_pago",
        ),
        type_=mysql.ENUM("efectivo", "debito", "credito", "transferencia", "otro"),
        existing_nullable=False,
    )
    op.drop_column("ventas", "lista_id")
    op.drop_column("ventas", "cliente_id")
    op.drop_constraint(
        "fk_detalle_ventas_presentacion_id_presentaciones", "detalle_ventas", type_="foreignkey"
    )
    op.drop_index("ix_detalle_ventas_presentacion_id", table_name="detalle_ventas")
    op.drop_column("detalle_ventas", "factor")
    op.drop_column("detalle_ventas", "cantidad_presentacion")
    op.drop_column("detalle_ventas", "presentacion_id")
    op.drop_constraint(
        "fk_detalle_compras_presentacion_id_presentaciones", "detalle_compras", type_="foreignkey"
    )
    op.drop_index("ix_detalle_compras_presentacion_id", table_name="detalle_compras")
    op.drop_column("detalle_compras", "factor")
    op.drop_column("detalle_compras", "cantidad_presentacion")
    op.drop_column("detalle_compras", "presentacion_id")
    op.drop_table("detalle_pedidos")
    op.drop_table("presentaciones")
    op.drop_table("precios_lista")
    op.drop_table("pedidos")
    op.drop_table("imputaciones")
    op.drop_table("cobros")
    op.drop_table("clientes")
    op.drop_table("listas_precios")

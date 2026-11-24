"""Esquema inicial de aemicode-stock.

Revision ID: 0001
Revises: (ninguna)
Create Date: 2026-11-23

Contenido:
- 16 tablas InnoDB/utf8mb4 con claves primarias, foráneas (RESTRICT), únicas,
  índices (incluido FULLTEXT) y restricciones CHECK.
- Secuencias base ('venta', 'compra').
- Triggers de integridad:
    * Inmutabilidad: movimientos_stock, auditoria, detalle_ventas, detalle_compras
      (sin UPDATE ni DELETE); ventas y compras sin DELETE y con única transición
      permitida confirmada -> anulada.
    * Stock: una variante nace con stock 0; el stock SOLO cambia al insertar un
      movimiento (trg_movimientos_stock_ai) y cualquier otra modificación de
      variantes.stock_actual se rechaza (trg_variantes_bu). Esto garantiza:
          stock_actual = SUM(signo * cantidad) de sus movimientos.

ARCHIVO CONGELADO: no modificar una vez aplicado en una instalación.
Los cambios de esquema van en migraciones nuevas.
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _signal(mensaje: str) -> str:
    if len(mensaje) > 128:  # límite de MESSAGE_TEXT en MySQL
        raise ValueError(f"Mensaje de SIGNAL demasiado largo: {mensaje}")
    return f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{mensaje}'"


# Tablas cuyas filas no pueden modificarse ni borrarse.
INMUTABLES = ("movimientos_stock", "auditoria", "detalle_ventas", "detalle_compras")
# Tablas cuyas filas no pueden borrarse.
SIN_BORRADO = ("ventas", "compras")

TRIGGERS: list[tuple[str, str]] = []

for _tabla in INMUTABLES:
    TRIGGERS.append(
        (
            f"trg_{_tabla}_bu",
            f"CREATE TRIGGER trg_{_tabla}_bu BEFORE UPDATE ON {_tabla} FOR EACH ROW "
            + _signal(f"INMUTABLE: los registros de {_tabla} no pueden modificarse"),
        )
    )
    TRIGGERS.append(
        (
            f"trg_{_tabla}_bd",
            f"CREATE TRIGGER trg_{_tabla}_bd BEFORE DELETE ON {_tabla} FOR EACH ROW "
            + _signal(f"INMUTABLE: los registros de {_tabla} no pueden eliminarse"),
        )
    )

for _tabla in SIN_BORRADO:
    TRIGGERS.append(
        (
            f"trg_{_tabla}_bd",
            f"CREATE TRIGGER trg_{_tabla}_bd BEFORE DELETE ON {_tabla} FOR EACH ROW "
            + _signal(f"SIN_BORRADO: los registros de {_tabla} se anulan, no se eliminan"),
        )
    )

TRIGGERS += [
    (
        "trg_ventas_bu",
        f"""CREATE TRIGGER trg_ventas_bu BEFORE UPDATE ON ventas FOR EACH ROW
BEGIN
  IF OLD.estado = 'anulada' THEN
    {_signal("VENTA_ANULADA: una venta anulada no puede modificarse")};
  END IF;
  IF NOT (NEW.id <=> OLD.id AND NEW.numero <=> OLD.numero AND NEW.usuario_id <=> OLD.usuario_id
          AND NEW.fecha <=> OLD.fecha AND NEW.cliente_nombre <=> OLD.cliente_nombre
          AND NEW.subtotal <=> OLD.subtotal AND NEW.descuento <=> OLD.descuento
          AND NEW.total <=> OLD.total AND NEW.metodo_pago <=> OLD.metodo_pago
          AND NEW.clave_idempotencia <=> OLD.clave_idempotencia
          AND NEW.hash_payload <=> OLD.hash_payload AND NEW.creado_en <=> OLD.creado_en) THEN
    {_signal("VENTA_INMUTABLE: solo se permite anular la venta")};
  END IF;
  IF NEW.estado <> 'anulada' OR NEW.anulada_por IS NULL OR NEW.anulada_en IS NULL
     OR NEW.motivo_anulacion IS NULL THEN
    {_signal("ANULACION_INCOMPLETA: se requiere usuario, fecha y motivo de anulacion")};
  END IF;
END""",
    ),
    (
        "trg_compras_bu",
        f"""CREATE TRIGGER trg_compras_bu BEFORE UPDATE ON compras FOR EACH ROW
BEGIN
  IF OLD.estado = 'anulada' THEN
    {_signal("COMPRA_ANULADA: una compra anulada no puede modificarse")};
  END IF;
  IF NOT (NEW.id <=> OLD.id AND NEW.numero <=> OLD.numero AND NEW.proveedor_id <=> OLD.proveedor_id
          AND NEW.usuario_id <=> OLD.usuario_id AND NEW.fecha <=> OLD.fecha
          AND NEW.nro_comprobante <=> OLD.nro_comprobante AND NEW.total <=> OLD.total
          AND NEW.notas <=> OLD.notas AND NEW.clave_idempotencia <=> OLD.clave_idempotencia
          AND NEW.hash_payload <=> OLD.hash_payload AND NEW.creado_en <=> OLD.creado_en) THEN
    {_signal("COMPRA_INMUTABLE: solo se permite anular la compra")};
  END IF;
  IF NEW.estado <> 'anulada' OR NEW.anulada_por IS NULL OR NEW.anulada_en IS NULL
     OR NEW.motivo_anulacion IS NULL THEN
    {_signal("ANULACION_INCOMPLETA: se requiere usuario, fecha y motivo de anulacion")};
  END IF;
END""",
    ),
    (
        "trg_variantes_bi",
        f"""CREATE TRIGGER trg_variantes_bi BEFORE INSERT ON variantes FOR EACH ROW
BEGIN
  IF NEW.stock_actual <> 0 THEN
    {_signal("STOCK_SIN_MOVIMIENTO: la variante se crea con stock 0 y el inicial se registra como movimiento")};
  END IF;
END""",
    ),
    (
        "trg_variantes_bu",
        f"""CREATE TRIGGER trg_variantes_bu BEFORE UPDATE ON variantes FOR EACH ROW
BEGIN
  DECLARE v_anterior INT;
  DECLARE v_posterior INT;
  IF NEW.id <> OLD.id THEN
    {_signal("ID_INMUTABLE: el id de una variante no puede cambiar")};
  END IF;
  IF NEW.stock_actual <> OLD.stock_actual THEN
    SET v_anterior = (SELECT m.stock_anterior FROM movimientos_stock m
                      WHERE m.variante_id = OLD.id ORDER BY m.id DESC LIMIT 1);
    SET v_posterior = (SELECT m.stock_posterior FROM movimientos_stock m
                       WHERE m.variante_id = OLD.id ORDER BY m.id DESC LIMIT 1);
    IF v_anterior IS NULL OR v_anterior <> OLD.stock_actual OR v_posterior <> NEW.stock_actual THEN
      {_signal("STOCK_SIN_MOVIMIENTO: el stock solo cambia mediante un movimiento registrado")};
    END IF;
  END IF;
END""",
    ),
    (
        "trg_movimientos_stock_bi",
        f"""CREATE TRIGGER trg_movimientos_stock_bi BEFORE INSERT ON movimientos_stock FOR EACH ROW
BEGIN
  DECLARE v_stock INT;
  SET v_stock = (SELECT v.stock_actual FROM variantes v WHERE v.id = NEW.variante_id);
  IF v_stock IS NULL OR NEW.stock_anterior <> v_stock THEN
    {_signal("MOVIMIENTO_DESINCRONIZADO: stock_anterior no coincide con el stock actual de la variante")};
  END IF;
  IF NEW.tipo = 'stock_inicial'
     AND EXISTS (SELECT 1 FROM movimientos_stock m WHERE m.variante_id = NEW.variante_id) THEN
    {_signal("STOCK_INICIAL_DUPLICADO: la variante ya tiene movimientos")};
  END IF;
END""",
    ),
    (
        "trg_movimientos_stock_ai",
        "CREATE TRIGGER trg_movimientos_stock_ai AFTER INSERT ON movimientos_stock FOR EACH ROW "
        "UPDATE variantes SET stock_actual = NEW.stock_posterior WHERE id = NEW.variante_id",
    ),
]

TABLAS = (
    "categorias",
    "proveedores",
    "secuencias",
    "usuarios",
    "auditoria",
    "compras",
    "configuracion",
    "idempotencia",
    "importaciones",
    "productos",
    "ventas",
    "producto_proveedor",
    "variantes",
    "detalle_compras",
    "detalle_ventas",
    "movimientos_stock",
)


def upgrade() -> None:
    op.create_table(
        "categorias",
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
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_categorias_nombre_no_vacio")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categorias")),
        sa.UniqueConstraint("nombre", name="uq_categorias_nombre"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "proveedores",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("nombre_comercial", sa.String(length=160), nullable=False),
        sa.Column("razon_social", sa.String(length=160), nullable=True),
        sa.Column("cuit", mysql.CHAR(length=11), nullable=True),
        sa.Column("telefono", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=190), nullable=True),
        sa.Column("direccion", sa.String(length=255), nullable=True),
        sa.Column("notas", sa.Text(), nullable=True),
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
            "cuit IS NULL OR cuit REGEXP '^[0-9]{11}$'", name=op.f("ck_proveedores_cuit_formato")
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(nombre_comercial)) > 0", name=op.f("ck_proveedores_nombre_no_vacio")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proveedores")),
        sa.UniqueConstraint("cuit", name="uq_proveedores_cuit"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "secuencias",
        sa.Column("nombre", sa.String(length=40), nullable=False),
        sa.Column(
            "ultimo_valor", mysql.BIGINT(unsigned=True), server_default=sa.text("0"), nullable=False
        ),
        sa.PrimaryKeyConstraint("nombre", name=op.f("pk_secuencias")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "usuarios",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=190), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("rol", sa.Enum("admin", "empleado", name="rol_usuario"), nullable=False),
        sa.Column("activo", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "version_sesion",
            mysql.INTEGER(unsigned=True),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "intentos_fallidos",
            mysql.SMALLINT(unsigned=True),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("bloqueado_hasta", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("ultimo_login", mysql.DATETIME(fsp=6), nullable=True),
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
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_usuarios_nombre_no_vacio")
        ),
        sa.CheckConstraint("version_sesion >= 1", name=op.f("ck_usuarios_version_sesion_positiva")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usuarios")),
        sa.UniqueConstraint("email", name="uq_usuarios_email"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "auditoria",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("accion", sa.String(length=60), nullable=False),
        sa.Column("entidad", sa.String(length=60), nullable=False),
        sa.Column("entidad_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("datos_antes", sa.JSON(), nullable=True),
        sa.Column("datos_despues", sa.JSON(), nullable=True),
        sa.Column("ip", sa.VARBINARY(length=16), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("request_id", mysql.CHAR(length=32), nullable=True),
        sa.Column(
            "fecha",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_auditoria_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auditoria")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "compras",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("numero", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("proveedor_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("fecha", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("nro_comprobante", sa.String(length=50), nullable=True),
        sa.Column("total", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column(
            "estado",
            sa.Enum("confirmada", "anulada", name="estado_compra"),
            server_default="confirmada",
            nullable=False,
        ),
        sa.Column("anulada_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("anulada_en", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("motivo_anulacion", sa.String(length=255), nullable=True),
        sa.Column("notas", sa.String(length=500), nullable=True),
        sa.Column("clave_idempotencia", mysql.CHAR(length=36), nullable=False),
        sa.Column("hash_payload", mysql.CHAR(length=64), nullable=False),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(estado = 'confirmada' AND anulada_en IS NULL AND motivo_anulacion IS NULL) OR (estado = 'anulada' AND anulada_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name=op.f("ck_compras_anulacion_coherente"),
        ),
        sa.CheckConstraint("total >= 0", name=op.f("ck_compras_total_no_negativo")),
        sa.ForeignKeyConstraint(
            ["anulada_por"], ["usuarios.id"], name="fk_compras_anulada_por_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["proveedor_id"], ["proveedores.id"], name="fk_compras_proveedor_id_proveedores"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_compras_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compras")),
        sa.UniqueConstraint("clave_idempotencia", name="uq_compras_clave_idempotencia"),
        sa.UniqueConstraint("numero", name="uq_compras_numero"),
        sa.UniqueConstraint(
            "proveedor_id", "nro_comprobante", name="uq_compras_proveedor_id_nro_comprobante"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "configuracion",
        sa.Column("clave", sa.String(length=80), nullable=False),
        sa.Column("valor", sa.JSON(), nullable=False),
        sa.Column("actualizado_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "actualizado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actualizado_por"], ["usuarios.id"], name="fk_configuracion_actualizado_por_usuarios"
        ),
        sa.PrimaryKeyConstraint("clave", name=op.f("pk_configuracion")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "idempotencia",
        sa.Column("clave", sa.String(length=80), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("endpoint", sa.String(length=120), nullable=False),
        sa.Column("hash_payload", mysql.CHAR(length=64), nullable=False),
        sa.Column("estado_http", mysql.SMALLINT(unsigned=True), nullable=False),
        sa.Column("respuesta", sa.JSON(), nullable=True),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_idempotencia_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("clave", name=op.f("pk_idempotencia")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "importaciones",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("archivo_nombre", sa.String(length=255), nullable=False),
        sa.Column("hash_archivo", mysql.CHAR(length=64), nullable=False),
        sa.Column(
            "estado",
            sa.Enum("previsualizada", "confirmada", "descartada", name="estado_importacion"),
            server_default="previsualizada",
            nullable=False,
        ),
        sa.Column(
            "filas_total", mysql.INTEGER(unsigned=True), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "filas_ok", mysql.INTEGER(unsigned=True), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "filas_error", mysql.INTEGER(unsigned=True), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("errores", sa.JSON(), nullable=True),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("confirmada_en", mysql.DATETIME(fsp=6), nullable=True),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_importaciones_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_importaciones")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "productos",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("nombre", sa.String(length=160), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=True),
        sa.Column("categoria_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("imagen_path", sa.String(length=255), nullable=True),
        sa.Column("tiene_variantes", sa.Boolean(), server_default=sa.text("0"), nullable=False),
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
            "CHAR_LENGTH(TRIM(nombre)) > 0", name=op.f("ck_productos_nombre_no_vacio")
        ),
        sa.ForeignKeyConstraint(
            ["categoria_id"], ["categorias.id"], name="fk_productos_categoria_id_categorias"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_productos")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "ventas",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("numero", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("fecha", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("cliente_nombre", sa.String(length=120), nullable=True),
        sa.Column("subtotal", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column(
            "descuento",
            mysql.DECIMAL(precision=14, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("total", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column(
            "metodo_pago",
            sa.Enum("efectivo", "debito", "credito", "transferencia", "otro", name="metodo_pago"),
            nullable=False,
        ),
        sa.Column(
            "estado",
            sa.Enum("confirmada", "anulada", name="estado_venta"),
            server_default="confirmada",
            nullable=False,
        ),
        sa.Column("anulada_por", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("anulada_en", mysql.DATETIME(fsp=6), nullable=True),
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
            "(estado = 'confirmada' AND anulada_en IS NULL AND motivo_anulacion IS NULL) OR (estado = 'anulada' AND anulada_en IS NOT NULL AND motivo_anulacion IS NOT NULL)",
            name=op.f("ck_ventas_anulacion_coherente"),
        ),
        sa.CheckConstraint(
            "descuento >= 0 AND descuento <= subtotal", name=op.f("ck_ventas_descuento_valido")
        ),
        sa.CheckConstraint("subtotal >= 0", name=op.f("ck_ventas_subtotal_no_negativo")),
        sa.CheckConstraint("total = subtotal - descuento", name=op.f("ck_ventas_total_exacto")),
        sa.ForeignKeyConstraint(
            ["anulada_por"], ["usuarios.id"], name="fk_ventas_anulada_por_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_ventas_usuario_id_usuarios"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ventas")),
        sa.UniqueConstraint("clave_idempotencia", name="uq_ventas_clave_idempotencia"),
        sa.UniqueConstraint("numero", name="uq_ventas_numero"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "producto_proveedor",
        sa.Column("producto_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("proveedor_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("codigo_proveedor", sa.String(length=64), nullable=True),
        sa.Column(
            "creado_en",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["producto_id"], ["productos.id"], name="fk_producto_proveedor_producto_id_productos"
        ),
        sa.ForeignKeyConstraint(
            ["proveedor_id"],
            ["proveedores.id"],
            name="fk_producto_proveedor_proveedor_id_proveedores",
        ),
        sa.PrimaryKeyConstraint("producto_id", "proveedor_id", name=op.f("pk_producto_proveedor")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "variantes",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("producto_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("codigo_barras", sa.String(length=64), nullable=True),
        sa.Column("atributos", sa.JSON(), nullable=True),
        sa.Column("precio_compra", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("precio_venta", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("stock_actual", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("stock_minimo", sa.Integer(), server_default=sa.text("0"), nullable=False),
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
            "atributos IS NULL OR JSON_TYPE(atributos) = 'OBJECT'",
            name=op.f("ck_variantes_atributos_objeto"),
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(sku)) > 0", name=op.f("ck_variantes_sku_no_vacio")),
        sa.CheckConstraint(
            "precio_compra >= 0", name=op.f("ck_variantes_precio_compra_no_negativo")
        ),
        sa.CheckConstraint("precio_venta >= 0", name=op.f("ck_variantes_precio_venta_no_negativo")),
        sa.CheckConstraint("stock_actual >= 0", name=op.f("ck_variantes_stock_no_negativo")),
        sa.CheckConstraint("stock_minimo >= 0", name=op.f("ck_variantes_stock_minimo_no_negativo")),
        sa.ForeignKeyConstraint(
            ["producto_id"], ["productos.id"], name="fk_variantes_producto_id_productos"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_variantes")),
        sa.UniqueConstraint("codigo_barras", name="uq_variantes_codigo_barras"),
        sa.UniqueConstraint("sku", name="uq_variantes_sku"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "detalle_compras",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("compra_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("costo_unitario", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("subtotal", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.CheckConstraint("cantidad > 0", name=op.f("ck_detalle_compras_cantidad_positiva")),
        sa.CheckConstraint(
            "costo_unitario >= 0", name=op.f("ck_detalle_compras_costo_no_negativo")
        ),
        sa.CheckConstraint(
            "subtotal = cantidad * costo_unitario", name=op.f("ck_detalle_compras_subtotal_exacto")
        ),
        sa.ForeignKeyConstraint(
            ["compra_id"], ["compras.id"], name="fk_detalle_compras_compra_id_compras"
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_detalle_compras_variante_id_variantes"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detalle_compras")),
        sa.UniqueConstraint(
            "compra_id", "variante_id", name="uq_detalle_compras_compra_id_variante_id"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "detalle_ventas",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("venta_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("precio_unitario", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("costo_unitario", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("subtotal", mysql.DECIMAL(precision=14, scale=2), nullable=False),
        sa.CheckConstraint("cantidad > 0", name=op.f("ck_detalle_ventas_cantidad_positiva")),
        sa.CheckConstraint("costo_unitario >= 0", name=op.f("ck_detalle_ventas_costo_no_negativo")),
        sa.CheckConstraint(
            "precio_unitario >= 0", name=op.f("ck_detalle_ventas_precio_no_negativo")
        ),
        sa.CheckConstraint(
            "subtotal = cantidad * precio_unitario", name=op.f("ck_detalle_ventas_subtotal_exacto")
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_detalle_ventas_variante_id_variantes"
        ),
        sa.ForeignKeyConstraint(
            ["venta_id"], ["ventas.id"], name="fk_detalle_ventas_venta_id_ventas"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detalle_ventas")),
        sa.UniqueConstraint(
            "venta_id", "variante_id", name="uq_detalle_ventas_venta_id_variante_id"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "movimientos_stock",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("variante_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("usuario_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column(
            "tipo",
            sa.Enum(
                "stock_inicial",
                "entrada_compra",
                "anulacion_venta",
                "ajuste_positivo",
                "devolucion_cliente",
                "salida_venta",
                "ajuste_negativo",
                "perdida",
                "danado",
                "devolucion_proveedor",
                name="tipo_movimiento",
            ),
            nullable=False,
        ),
        sa.Column("signo", mysql.TINYINT(), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("stock_anterior", sa.Integer(), nullable=False),
        sa.Column("stock_posterior", sa.Integer(), nullable=False),
        sa.Column("motivo", sa.String(length=255), nullable=False),
        sa.Column(
            "referencia_tipo",
            sa.Enum("venta", "compra", "ajuste", "importacion", name="referencia_tipo"),
            nullable=True,
        ),
        sa.Column("referencia_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("clave_idempotencia", sa.String(length=80), nullable=False),
        sa.Column(
            "fecha",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(signo = 1 AND tipo IN ('stock_inicial', 'entrada_compra', 'anulacion_venta', 'ajuste_positivo', 'devolucion_cliente')) OR (signo = -1 AND tipo IN ('salida_venta', 'ajuste_negativo', 'perdida', 'danado', 'devolucion_proveedor'))",
            name=op.f("ck_movimientos_stock_signo_segun_tipo"),
        ),
        sa.CheckConstraint(
            "(referencia_tipo IS NULL AND referencia_id IS NULL) OR (referencia_tipo IS NOT NULL AND referencia_id IS NOT NULL)",
            name=op.f("ck_movimientos_stock_referencia_completa"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(motivo)) > 0", name=op.f("ck_movimientos_stock_motivo_obligatorio")
        ),
        sa.CheckConstraint("cantidad > 0", name=op.f("ck_movimientos_stock_cantidad_positiva")),
        sa.CheckConstraint(
            "stock_anterior >= 0", name=op.f("ck_movimientos_stock_anterior_no_negativo")
        ),
        sa.CheckConstraint(
            "stock_posterior = stock_anterior + signo * cantidad",
            name=op.f("ck_movimientos_stock_aritmetica_exacta"),
        ),
        sa.CheckConstraint(
            "stock_posterior >= 0", name=op.f("ck_movimientos_stock_posterior_no_negativo")
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"], ["usuarios.id"], name="fk_movimientos_stock_usuario_id_usuarios"
        ),
        sa.ForeignKeyConstraint(
            ["variante_id"], ["variantes.id"], name="fk_movimientos_stock_variante_id_variantes"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_movimientos_stock")),
        sa.UniqueConstraint("clave_idempotencia", name="uq_movimientos_stock_clave_idempotencia"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_proveedores_nombre_comercial", "proveedores", ["nombre_comercial"], unique=False
    )
    op.create_index("ix_usuarios_rol_activo", "usuarios", ["rol", "activo"], unique=False)
    op.create_index(
        "ix_auditoria_entidad_entidad_id", "auditoria", ["entidad", "entidad_id"], unique=False
    )
    op.create_index("ix_auditoria_fecha", "auditoria", ["fecha"], unique=False)
    op.create_index(
        "ix_auditoria_usuario_id_fecha", "auditoria", ["usuario_id", "fecha"], unique=False
    )
    op.create_index("ix_compras_anulada_por", "compras", ["anulada_por"], unique=False)
    op.create_index("ix_compras_fecha_estado", "compras", ["fecha", "estado"], unique=False)
    op.create_index("ix_compras_usuario_id_fecha", "compras", ["usuario_id", "fecha"], unique=False)
    op.create_index(
        "ix_configuracion_actualizado_por", "configuracion", ["actualizado_por"], unique=False
    )
    op.create_index("ix_idempotencia_creado_en", "idempotencia", ["creado_en"], unique=False)
    op.create_index("ix_idempotencia_usuario_id", "idempotencia", ["usuario_id"], unique=False)
    op.create_index(
        "ix_importaciones_hash_archivo_estado",
        "importaciones",
        ["hash_archivo", "estado"],
        unique=False,
    )
    op.create_index(
        "ix_importaciones_usuario_id_creado_en",
        "importaciones",
        ["usuario_id", "creado_en"],
        unique=False,
    )
    op.create_index(
        "ft_productos_nombre_descripcion",
        "productos",
        ["nombre", "descripcion"],
        unique=False,
        mysql_prefix="FULLTEXT",
    )
    op.create_index(
        "ix_productos_categoria_id_activo", "productos", ["categoria_id", "activo"], unique=False
    )
    op.create_index("ix_productos_nombre", "productos", ["nombre"], unique=False)
    op.create_index("ix_ventas_anulada_por", "ventas", ["anulada_por"], unique=False)
    op.create_index("ix_ventas_fecha_estado", "ventas", ["fecha", "estado"], unique=False)
    op.create_index("ix_ventas_usuario_id_fecha", "ventas", ["usuario_id", "fecha"], unique=False)
    op.create_index(
        "ix_producto_proveedor_proveedor_id", "producto_proveedor", ["proveedor_id"], unique=False
    )
    op.create_index(
        "ix_variantes_activo_stock_actual", "variantes", ["activo", "stock_actual"], unique=False
    )
    op.create_index(
        "ix_variantes_producto_id_activo", "variantes", ["producto_id", "activo"], unique=False
    )
    op.create_index(
        "ix_detalle_compras_variante_id", "detalle_compras", ["variante_id"], unique=False
    )
    op.create_index(
        "ix_detalle_ventas_variante_id", "detalle_ventas", ["variante_id"], unique=False
    )
    op.create_index("ix_movimientos_stock_fecha", "movimientos_stock", ["fecha"], unique=False)
    op.create_index(
        "ix_movimientos_stock_referencia",
        "movimientos_stock",
        ["referencia_tipo", "referencia_id"],
        unique=False,
    )
    op.create_index(
        "ix_movimientos_stock_tipo_fecha", "movimientos_stock", ["tipo", "fecha"], unique=False
    )
    op.create_index(
        "ix_movimientos_stock_usuario_id_fecha",
        "movimientos_stock",
        ["usuario_id", "fecha"],
        unique=False,
    )
    op.create_index(
        "ix_movimientos_stock_variante_id_id",
        "movimientos_stock",
        ["variante_id", "id"],
        unique=False,
    )

    # Secuencias de numeración (estructura, no datos de prueba).
    secuencias = sa.table(
        "secuencias", sa.column("nombre", sa.String), sa.column("ultimo_valor", sa.BigInteger)
    )
    op.bulk_insert(
        secuencias,
        [{"nombre": "venta", "ultimo_valor": 0}, {"nombre": "compra", "ultimo_valor": 0}],
    )

    for _nombre, sql in TRIGGERS:
        op.execute(sql)


def downgrade() -> None:
    """Elimina TODO el esquema. Destructivo: se bloquea si hay operaciones registradas."""
    if not context.is_offline_mode():
        conexion = op.get_bind()
        hay_datos = conexion.execute(
            sa.text(
                "SELECT (SELECT COUNT(*) FROM movimientos_stock) + (SELECT COUNT(*) FROM ventas)"
            )
        ).scalar()
        if hay_datos and os.environ.get("STOCK_PERMITIR_DOWNGRADE_DESTRUCTIVO") != "1":
            raise RuntimeError(
                "La base tiene movimientos o ventas registradas: el downgrade borraría el historial. "
                "Hacé un respaldo y definí STOCK_PERMITIR_DOWNGRADE_DESTRUCTIVO=1 si realmente corresponde."
            )
    for nombre, _sql in reversed(TRIGGERS):
        op.execute(f"DROP TRIGGER IF EXISTS {nombre}")
    for tabla in reversed(TABLAS):
        op.drop_table(tabla)

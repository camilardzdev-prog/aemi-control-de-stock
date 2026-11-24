"""Tablas de soporte: auditoría, configuración, secuencias, idempotencia e importaciones."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Enum, ForeignKey, Index, String
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, AHORA_ON_UPDATE, CERO, DT6, ID, TABLE_OPTS
from app.extensions import db


class Auditoria(db.Model):
    """Registro inmutable de acciones administrativas (triggers + GRANTs)."""

    __tablename__ = "auditoria"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_auditoria_usuario_id_usuarios")
    )
    accion: Mapped[str] = mapped_column(String(60), nullable=False)
    entidad: Mapped[str] = mapped_column(String(60), nullable=False)
    entidad_id: Mapped[int | None] = mapped_column(ID)
    # Nunca incluir contraseñas, hashes ni tokens en estos campos.
    datos_antes: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    datos_despues: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    ip: Mapped[bytes | None] = mapped_column(mysql.VARBINARY(16))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    request_id: Mapped[str | None] = mapped_column(mysql.CHAR(32))
    fecha: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        Index("ix_auditoria_entidad_entidad_id", "entidad", "entidad_id"),
        Index("ix_auditoria_usuario_id_fecha", "usuario_id", "fecha"),
        Index("ix_auditoria_fecha", "fecha"),
        TABLE_OPTS,
    )


class Configuracion(db.Model):
    """Datos del negocio, moneda (ARS por defecto), zona horaria y preferencias."""

    __tablename__ = "configuracion"

    clave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[dict] = mapped_column(JSON, nullable=False)
    actualizado_por: Mapped[int | None] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_configuracion_actualizado_por_usuarios")
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (Index("ix_configuracion_actualizado_por", "actualizado_por"), TABLE_OPTS)


class Secuencia(db.Model):
    """Numeración correlativa sin huecos ni duplicados (se bloquea con FOR UPDATE)."""

    __tablename__ = "secuencias"

    nombre: Mapped[str] = mapped_column(String(40), primary_key=True)
    ultimo_valor: Mapped[int] = mapped_column(
        mysql.BIGINT(unsigned=True), nullable=False, server_default=CERO
    )

    __table_args__ = (TABLE_OPTS,)


class Idempotencia(db.Model):
    """Respuestas ya emitidas por clave, para operaciones que no son ventas ni compras."""

    __tablename__ = "idempotencia"

    clave: Mapped[str] = mapped_column(String(80), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_idempotencia_usuario_id_usuarios"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    hash_payload: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    estado_http: Mapped[int] = mapped_column(mysql.SMALLINT(unsigned=True), nullable=False)
    respuesta: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)

    __table_args__ = (
        Index("ix_idempotencia_usuario_id", "usuario_id"),
        Index("ix_idempotencia_creado_en", "creado_en"),
        TABLE_OPTS,
    )


ESTADOS_IMPORTACION = ("previsualizada", "confirmada", "descartada")


class Importacion(db.Model):
    __tablename__ = "importaciones"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ID, ForeignKey("usuarios.id", name="fk_importaciones_usuario_id_usuarios"), nullable=False
    )
    archivo_nombre: Mapped[str] = mapped_column(String(255), nullable=False)
    hash_archivo: Mapped[str] = mapped_column(mysql.CHAR(64), nullable=False)
    estado: Mapped[str] = mapped_column(
        Enum(*ESTADOS_IMPORTACION, name="estado_importacion"),
        nullable=False,
        server_default="previsualizada",
    )
    filas_total: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), nullable=False, server_default=CERO
    )
    filas_ok: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), nullable=False, server_default=CERO
    )
    filas_error: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), nullable=False, server_default=CERO
    )
    errores: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    confirmada_en: Mapped[datetime | None] = mapped_column(DT6)

    __table_args__ = (
        Index("ix_importaciones_usuario_id_creado_en", "usuario_id", "creado_en"),
        Index("ix_importaciones_hash_archivo_estado", "hash_archivo", "estado"),
        TABLE_OPTS,
    )

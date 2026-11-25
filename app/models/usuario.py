from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Enum, Index, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, AHORA_ON_UPDATE, CERO, DT6, ID, TABLE_OPTS, UNO, VERDADERO
from app.extensions import db

# El orden importa: es el del ENUM de MySQL (migración 0002).
ROLES = ("admin", "empleado", "caja", "deposito", "auditor")


class Usuario(db.Model):
    __tablename__ = "usuarios"

    # --- Interfaz de Flask-Login -------------------------------------------------
    # El identificador de sesión incluye version_sesion: al incrementarla, todas las
    # sesiones previas del usuario quedan inválidas (ver app/security/auth.py).
    def get_id(self) -> str:
        return f"{self.id}:{self.version_sesion}"

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_active(self) -> bool:
        return bool(self.activo)

    @property
    def is_anonymous(self) -> bool:
        return False

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(190), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    rol: Mapped[str] = mapped_column(Enum(*ROLES, name="rol_usuario"), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    # Se incrementa al cambiar contraseña/rol o desactivar: invalida sesiones abiertas.
    version_sesion: Mapped[int] = mapped_column(
        mysql.INTEGER(unsigned=True), nullable=False, server_default=UNO
    )
    intentos_fallidos: Mapped[int] = mapped_column(
        mysql.SMALLINT(unsigned=True), nullable=False, server_default=CERO
    )
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DT6)
    ultimo_login: Mapped[datetime | None] = mapped_column(DT6)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("email", name="uq_usuarios_email"),
        Index("ix_usuarios_rol_activo", "rol", "activo"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        CheckConstraint("version_sesion >= 1", name="version_sesion_positiva"),
        TABLE_OPTS,
    )

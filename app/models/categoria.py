from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import AHORA, AHORA_ON_UPDATE, DT6, ID, TABLE_OPTS, VERDADERO
from app.extensions import db


class Categoria(db.Model):
    __tablename__ = "categorias"

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(80), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(String(255))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=VERDADERO)
    creado_en: Mapped[datetime] = mapped_column(DT6, nullable=False, server_default=AHORA)
    actualizado_en: Mapped[datetime] = mapped_column(
        DT6, nullable=False, server_default=AHORA_ON_UPDATE
    )

    __table_args__ = (
        UniqueConstraint("nombre", name="uq_categorias_nombre"),
        CheckConstraint("CHAR_LENGTH(TRIM(nombre)) > 0", name="nombre_no_vacio"),
        TABLE_OPTS,
    )

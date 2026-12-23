"""Lo que comparten las consultas de los listados: buscar un texto y acotar un período."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select
from sqlalchemy.orm import InstrumentedAttribute


def patron_like(texto: str, *, prefijo: bool = False) -> str:
    """Escapa comodines de LIKE: buscar "50%" no debe coincidir con todo."""
    escapado = texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escapado}%" if prefijo else f"%{escapado}%"


@dataclass(frozen=True)
class Periodo:
    """Límites en UTC, como guarda las fechas la base."""

    inicio: datetime | None = None
    fin: datetime | None = None  # no incluido

    def filtrar[C: Select[*tuple[Any, ...]]](
        self, consulta: C, columna: InstrumentedAttribute[datetime]
    ) -> C:
        if self.inicio:
            consulta = consulta.where(columna >= self.inicio)
        if self.fin:
            consulta = consulta.where(columna < self.fin)
        return consulta

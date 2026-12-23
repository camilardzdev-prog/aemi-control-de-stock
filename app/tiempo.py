"""Hora actual en el formato que guarda la base."""

from __future__ import annotations

from datetime import UTC, datetime


def ahora_utc() -> datetime:
    """UTC sin zona: las columnas DATETIME de MySQL no la guardan."""
    return datetime.now(UTC).replace(tzinfo=None)

"""Serialización JSON de la API.

- Fechas/horas: ISO-8601 en UTC con sufijo "Z" (la base guarda todo en UTC).
- Decimal: texto exacto ("1500.50"); nunca float, para no perder centavos.
- UTF-8 sin escapar (acentos y ñ legibles).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from flask.json.provider import DefaultJSONProvider


def _por_defecto(o: Any) -> Any:
    if isinstance(o, datetime):
        if o.tzinfo is None:
            o = o.replace(tzinfo=UTC)
        return o.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, Decimal):
        return format(o, "f")
    return DefaultJSONProvider.default(o)


class ProveedorJSON(DefaultJSONProvider):
    ensure_ascii = False
    sort_keys = False
    default = staticmethod(_por_defecto)

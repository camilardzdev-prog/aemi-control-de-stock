"""Validaciones y normalizaciones reutilizables (email, CUIT, moneda, zona horaria)."""

from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_PESOS_CUIT = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_MONEDA = re.compile(r"^[A-Z]{3}$")


def normalizar_email(valor: str) -> str | None:
    """Email en minúsculas, o None si es inválido."""
    email = (valor or "").strip().lower()
    if len(email) > 190 or not _EMAIL.match(email):
        return None
    return email


def normalizar_cuit(valor: str) -> str | None:
    """CUIT/CUIL de 11 dígitos con dígito verificador válido, o None si es inválido.

    Acepta guiones y espacios ("20-12345678-6") y devuelve solo dígitos.
    """
    digitos = re.sub(r"[\s-]", "", valor or "")
    if not re.fullmatch(r"\d{11}", digitos):
        return None
    suma = sum(int(d) * p for d, p in zip(digitos[:10], _PESOS_CUIT, strict=True))
    verificador = 11 - suma % 11
    if verificador == 11:
        verificador = 0
    if verificador == 10 or verificador != int(digitos[10]):
        return None
    return digitos


def moneda_valida(codigo: str) -> bool:
    return bool(_MONEDA.match(codigo or ""))


def zona_horaria_valida(nombre: str) -> bool:
    try:
        ZoneInfo(nombre)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False

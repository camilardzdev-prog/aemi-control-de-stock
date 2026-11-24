"""Rangos de fechas de los listados: ``semanas=N`` o ``desde``/``hasta`` (hora del negocio)."""

from __future__ import annotations

from datetime import date, timedelta

from flask import request

from app.errors import ValidacionError
from app.services import informes

MAX_SEMANAS = 520


def rango_por_semanas(zona) -> tuple[date | None, date | None]:
    """``semanas=N`` -> últimas N semanas (incluido hoy). Si no, ``desde``/``hasta``."""
    semanas = request.args.get("semanas")
    if semanas:
        if not semanas.isdigit() or not 1 <= int(semanas) <= MAX_SEMANAS:
            raise ValidacionError(
                details={"campos": {"semanas": f"Entero entre 1 y {MAX_SEMANAS}."}}
            )
        hasta = informes.hoy_local(zona)
        return hasta - timedelta(days=7 * int(semanas) - 1), hasta
    resultado = []
    for nombre in ("desde", "hasta"):
        valor = request.args.get(nombre)
        try:
            resultado.append(date.fromisoformat(valor) if valor else None)
        except ValueError:
            raise ValidacionError(details={"campos": {nombre: "Formato AAAA-MM-DD."}}) from None
    if resultado[0] and resultado[1] and resultado[0] > resultado[1]:
        raise ValidacionError(details={"campos": {"desde": "Debe ser anterior o igual a 'hasta'."}})
    return resultado[0], resultado[1]

"""Parámetros de la URL compartidos por los listados: enteros, fechas y rangos."""

from __future__ import annotations

from datetime import date, timedelta

from flask import request

from app.errors import ValidacionError
from app.services import informes

MAX_SEMANAS = 520
# Fuera de este rango no hay datos posibles y las cuentas con fechas se desbordan (error 500).
FECHA_MINIMA, FECHA_MAXIMA = date(1900, 1, 1), date(2999, 12, 31)


def entero_de(
    nombre: str,
    defecto: int | None = None,
    *,
    minimo: int | None = None,
    maximo: int | None = None,
) -> int | None:
    valor = request.args.get(nombre)
    if not valor:
        return defecto
    try:
        numero = int(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Debe ser un número entero."}}) from None
    if (minimo is not None and numero < minimo) or (maximo is not None and numero > maximo):
        raise ValidacionError(details={"campos": {nombre: f"Entre {minimo} y {maximo}."}})
    return numero


def fecha_de(nombre: str) -> date | None:
    """Parámetro de fecha de la URL (AAAA-MM-DD) o None si no vino."""
    valor = request.args.get(nombre)
    if not valor:
        return None
    try:
        fecha = date.fromisoformat(valor)
    except ValueError:
        raise ValidacionError(details={"campos": {nombre: "Formato AAAA-MM-DD."}}) from None
    if not FECHA_MINIMA <= fecha <= FECHA_MAXIMA:
        raise ValidacionError(details={"campos": {nombre: "Fecha fuera de rango."}})
    return fecha


def rango_por_semanas(zona) -> tuple[date | None, date | None]:
    """``semanas=N`` -> últimas N semanas (incluido hoy). Si no, ``desde``/``hasta``."""
    semanas = entero_de("semanas", minimo=1, maximo=MAX_SEMANAS)
    if semanas is not None:
        hasta = informes.hoy_local(zona)
        return hasta - timedelta(days=7 * semanas - 1), hasta
    desde, hasta = fecha_de("desde"), fecha_de("hasta")
    if desde and hasta and desde > hasta:
        raise ValidacionError(details={"campos": {"desde": "Debe ser anterior o igual a 'hasta'."}})
    return desde, hasta

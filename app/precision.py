"""Aritmética decimal exacta y redondeo comercial: ÚNICO lugar donde se redondea.

Reglas:
- Todos los importes y porcentajes son ``Decimal``; nunca ``float``.
- Redondeo comercial ``ROUND_HALF_UP`` (el ",5" se redondea hacia arriba en valor
  absoluto): 0,125 → 0,13 y -0,005 → -0,01. Es el redondeo habitual en comercios; el
  redondeo por defecto de Python (``ROUND_HALF_EVEN``, "bancario") daría 0,12.
- Las operaciones intermedias usan 40 dígitos de precisión: solo se redondea al final.
- Importes: 2 decimales. Porcentajes: 1 decimal (configurable por llamada).
- Tope de importe = el de las columnas ``DECIMAL(14,2)``; superarlo es un error de
  validación claro (422), no un error de base de datos.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

from app.errors import ValidacionError

CENTAVO = Decimal("0.01")
DECIMA = Decimal("0.1")
CERO = Decimal("0.00")
IMPORTE_MAXIMO = Decimal("999999999999.99")  # DECIMAL(14,2)
PRECISION_INTERMEDIA = 40


class ImporteExcedidoError(ValidacionError):
    code = "importe_excedido"
    message = "El importe supera el máximo admitido (999.999.999.999,99)."


def a_decimal(valor) -> Decimal:
    """Convierte sin perder exactitud. Un float se toma por su representación decimal."""
    if valor is None:
        return Decimal(0)
    if isinstance(valor, bool):
        raise TypeError("Un booleano no es un importe.")
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, int):
        return Decimal(valor)
    if isinstance(valor, float):
        return Decimal(repr(valor))  # 0.1 -> Decimal("0.1"), no 0.1000000000000000055...
    try:
        return Decimal(str(valor).strip())
    except InvalidOperation:
        raise ValueError(f"No es un número decimal: {valor!r}") from None


def redondear(valor, paso: Decimal = CENTAVO) -> Decimal:
    with localcontext() as contexto:
        contexto.prec = PRECISION_INTERMEDIA
        return a_decimal(valor).quantize(paso, rounding=ROUND_HALF_UP)


def dinero(valor) -> Decimal:
    """Importe redondeado a centavos con redondeo comercial."""
    return redondear(valor, CENTAVO)


def verificar_rango(importe: Decimal, *, campo: str = "total") -> Decimal:
    if abs(importe) > IMPORTE_MAXIMO:
        raise ImporteExcedidoError(details={"campos": {campo: [ImporteExcedidoError.message]}})
    return importe


def importe_linea(precio, cantidad: int, *, campo: str = "items") -> Decimal:
    """precio × cantidad, exacto y dentro del tope de las columnas de importe."""
    with localcontext() as contexto:
        contexto.prec = PRECISION_INTERMEDIA
        return verificar_rango(dinero(a_decimal(precio) * cantidad), campo=campo)


def sumar(importes) -> Decimal:
    with localcontext() as contexto:
        contexto.prec = PRECISION_INTERMEDIA
        return dinero(sum((a_decimal(i) for i in importes), Decimal(0)))


def porcentaje(parte, total, *, decimales: int = 1) -> Decimal | None:
    """parte / total × 100 redondeado; None si el total es cero (no hay base de comparación)."""
    total = a_decimal(total)
    if total == 0:
        return None
    with localcontext() as contexto:
        contexto.prec = PRECISION_INTERMEDIA
        return redondear(a_decimal(parte) / total * 100, Decimal(1).scaleb(-decimales))


def promedio(total, cantidad: int) -> Decimal:
    if not cantidad:
        return CERO
    with localcontext() as contexto:
        contexto.prec = PRECISION_INTERMEDIA
        return dinero(a_decimal(total) / cantidad)

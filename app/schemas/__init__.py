"""Validación de entrada (Marshmallow).

- Los esquemas rechazan campos desconocidos (``unknown=RAISE``): un cliente no puede
  "colar" campos como ``rol``, ``password_hash`` o ``stock_actual`` donde no corresponden.
- Los textos se recortan (espacios al inicio/fin), salvo las contraseñas.
- Importes: campo ``Dinero`` (Decimal exacto, máximo 2 decimales, nunca float).
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

from marshmallow import RAISE, Schema, ValidationError, fields, pre_load, validate

from app import precision
from app.errors import ValidacionError

_SIN_RECORTAR = frozenset({"password", "actual", "nueva"})


# Marshmallow trae sus mensajes en inglés, y la pantalla los muestra tal cual.
fields.Field.default_error_messages = {
    "required": "Obligatorio.",
    "null": "Obligatorio.",
    "validator_failed": "Valor inválido.",
}
fields.String.default_error_messages = {
    "invalid": "Debe ser un texto.",
    "invalid_utf8": "El texto tiene caracteres inválidos.",
}
fields.Number.default_error_messages = {
    "invalid": "Debe ser un número.",
    "too_large": "Número demasiado grande.",
}
fields.Integer.default_error_messages = {"invalid": "Debe ser un número entero."}
fields.Boolean.default_error_messages = {"invalid": "Debe ser verdadero o falso."}
fields.List.default_error_messages = {"invalid": "Debe ser una lista."}
fields.Mapping.default_error_messages = {"invalid": "Formato inválido."}
fields.Nested.default_error_messages = {"type": "Formato inválido."}
validate.Length.message_min = "Mínimo {min} caracteres."
validate.Length.message_max = "Máximo {max} caracteres."
validate.Length.message_all = "Entre {min} y {max} caracteres."
validate.Range.message_min = "Debe ser {{min}} o más."
validate.Range.message_max = "Debe ser {{max}} o menos."
validate.Range.message_all = "Debe estar entre {{min}} y {{max}}."
validate.OneOf.default_message = "Opción inválida."
validate.Regexp.default_message = "Formato inválido."


class EsquemaBase(Schema):
    class Meta:
        unknown = RAISE

    error_messages = {"type": "Formato inválido.", "unknown": "Campo desconocido."}

    @pre_load
    def _recortar_textos(self, datos, **kwargs):
        if isinstance(datos, dict):
            return {
                k: (v.strip() if isinstance(v, str) and k not in _SIN_RECORTAR else v)
                for k, v in datos.items()
            }
        return datos


class Dinero(fields.Field):
    """Importe no negativo con hasta 2 decimales. Acepta número o texto ("1500.50").

    Como texto solo se aceptan dígitos con punto o coma decimal, igual que el navegador
    (``static/js/core/decimal.js``): se rechazan la notación científica ("1e3"), los
    separadores de miles, "_", "+", ".5", "Infinity" y "NaN". Un número JSON (por ejemplo
    1500.5) se toma por su valor exacto.
    """

    MAXIMO = precision.IMPORTE_MAXIMO
    CENTAVOS = Decimal("0.01")
    TEXTO = re.compile(r"-?[0-9]+(?:[.,][0-9]*)?")  # solo dígitos ASCII (no "١٢٣" ni "１２")
    MENSAJE_TEXTO = "Importe inválido: usá solo números y hasta 2 decimales (ej. 1500.50)."

    def _deserialize(self, value, attr, data, **kwargs) -> Decimal:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValidationError("Debe ser un importe numérico.")
        if isinstance(value, str):
            texto = value.strip()
            if not self.TEXTO.fullmatch(texto):
                raise ValidationError(self.MENSAJE_TEXTO)
            importe = Decimal(texto.replace(",", "."))
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ValidationError("Importe inválido.")
            importe = precision.a_decimal(value)
        else:
            importe = Decimal(value)
        if not importe.is_finite():
            raise ValidationError("Importe inválido.")
        # El rango va antes que los decimales: quantize falla con más de 28 dígitos.
        if importe < 0:
            raise ValidationError("No puede ser negativo.")
        if importe > self.MAXIMO:
            raise ValidationError("Importe demasiado grande.")
        if importe != importe.quantize(self.CENTAVOS):
            raise ValidationError("Máximo 2 decimales.")
        return precision.dinero(importe)

    def _serialize(self, value, attr, obj, **kwargs):
        return None if value is None else format(value, "f")


def cargar(esquema: Schema, datos: Any) -> dict:
    if not isinstance(datos, dict):
        raise ValidacionError("El cuerpo debe ser un objeto JSON.", code="json_invalido")
    try:
        return esquema.load(datos)
    except ValidationError as exc:
        raise ValidacionError(details={"campos": exc.messages}) from None

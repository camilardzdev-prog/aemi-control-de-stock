"""Validación de entrada (Marshmallow).

- Los esquemas rechazan campos desconocidos (``unknown=RAISE``): un cliente no puede
  "colar" campos como ``rol``, ``password_hash`` o ``stock_actual`` donde no corresponden.
- Los textos se recortan (espacios al inicio/fin), salvo las contraseñas.
- Importes: campo ``Dinero`` (Decimal exacto, máximo 2 decimales, nunca float).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from marshmallow import RAISE, Schema, ValidationError, fields, pre_load

from app import precision
from app.errors import ValidacionError

_SIN_RECORTAR = frozenset({"password", "actual", "nueva"})


class EsquemaBase(Schema):
    class Meta:
        unknown = RAISE

    @pre_load
    def _recortar_textos(self, datos, **kwargs):
        if isinstance(datos, dict):
            return {
                k: (v.strip() if isinstance(v, str) and k not in _SIN_RECORTAR else v)
                for k, v in datos.items()
            }
        return datos


class Dinero(fields.Field):
    """Importe no negativo con hasta 2 decimales. Acepta número o texto ("1500.50")."""

    MAXIMO = precision.IMPORTE_MAXIMO
    CENTAVOS = Decimal("0.01")

    def _deserialize(self, value, attr, data, **kwargs) -> Decimal:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValidationError("Debe ser un importe numérico.")
        try:
            importe = Decimal(str(value).strip().replace(",", "."))
        except InvalidOperation:
            raise ValidationError("Importe inválido.") from None
        if not importe.is_finite():
            raise ValidationError("Importe inválido.")
        if importe != importe.quantize(self.CENTAVOS):
            raise ValidationError("Máximo 2 decimales.")
        if importe < 0:
            raise ValidationError("No puede ser negativo.")
        if importe > self.MAXIMO:
            raise ValidationError("Importe demasiado grande.")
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

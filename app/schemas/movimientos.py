from __future__ import annotations

from marshmallow import ValidationError, fields, validate, validates_schema

from app.schemas import EsquemaBase
from app.schemas.catalogo import MAX_STOCK
from app.services.stock import MAX_ITEMS_LOTE, TIPOS_MANUALES

_ERROR_TIPO = (
    "Tipo no permitido para carga manual "
    "(stock inicial, ventas y anulaciones se generan automáticamente)."
)


def _motivo():
    return fields.String(
        required=True,
        validate=validate.Length(
            min=3, max=255, error="El motivo debe tener entre 3 y 255 caracteres."
        ),
    )


class ItemMovimientoEsquema(EsquemaBase):
    variante_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    cantidad = fields.Integer(
        strict=True,
        required=True,
        validate=validate.Range(min=1, max=MAX_STOCK, error="Entero mayor que cero."),
    )


class MovimientoNuevoEsquema(EsquemaBase):
    tipo = fields.String(
        required=True,
        validate=validate.OneOf(
            sorted(TIPOS_MANUALES),
            error=_ERROR_TIPO,
        ),
    )
    motivo = _motivo()
    items = fields.List(
        fields.Nested(ItemMovimientoEsquema),
        required=True,
        validate=validate.Length(
            min=1, max=MAX_ITEMS_LOTE, error=f"Entre 1 y {MAX_ITEMS_LOTE} ítems."
        ),
    )

    @validates_schema
    def _sin_repetidos(self, datos, **kwargs):
        vistos: set[int] = set()
        errores = {}
        for i, item in enumerate(datos.get("items") or []):
            if item["variante_id"] in vistos:
                errores[i] = {"variante_id": ["Variante repetida en el lote: sumá las cantidades."]}
            vistos.add(item["variante_id"])
        if errores:
            raise ValidationError({"items": errores})


class ConteoEsquema(EsquemaBase):
    variante_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    cantidad_contada = fields.Integer(
        strict=True, required=True, validate=validate.Range(min=0, max=MAX_STOCK)
    )
    motivo = _motivo()

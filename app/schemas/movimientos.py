from __future__ import annotations

from marshmallow import ValidationError, fields, validate, validates_schema

from app.schemas import EsquemaBase
from app.schemas.catalogo import MAX_STOCK
from app.services.stock import MAX_ITEMS_LOTE, PREFIJO_CONTEO, TIPOS_MANUALES

MAX_MOTIVO_CONTEO = 255 - len(PREFIJO_CONTEO)  # el prefijo se guarda en la misma columna
_ERROR_TIPO = (
    "Tipo no permitido para carga manual "
    "(stock inicial, ventas y anulaciones se generan automáticamente)."
)


def _motivo(maximo: int = 255):
    return fields.String(
        required=True,
        validate=validate.Length(
            min=3, max=maximo, error=f"El motivo debe tener entre 3 y {maximo} caracteres."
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
        _rechazar_repetidos(datos.get("items") or [])


def _rechazar_repetidos(items: list[dict]) -> None:
    vistos: set[int] = set()
    errores = {}
    for i, item in enumerate(items):
        if item["variante_id"] in vistos:
            errores[i] = {"variante_id": ["Variante repetida en el lote: sumá las cantidades."]}
        vistos.add(item["variante_id"])
    if errores:
        raise ValidationError({"items": errores})


def _stock():
    return fields.Integer(strict=True, required=True, validate=validate.Range(min=0, max=MAX_STOCK))


class ConteoEsquema(EsquemaBase):
    variante_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    cantidad_contada = _stock()
    motivo = _motivo(MAX_MOTIVO_CONTEO)


class ItemConteoEsquema(EsquemaBase):
    variante_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    cantidad_contada = _stock()
    stock_visto = _stock()


class ConteoDeVariosEsquema(EsquemaBase):
    motivo = _motivo(MAX_MOTIVO_CONTEO)
    items = fields.List(
        fields.Nested(ItemConteoEsquema),
        required=True,
        validate=validate.Length(
            min=1, max=MAX_ITEMS_LOTE, error=f"Entre 1 y {MAX_ITEMS_LOTE} productos."
        ),
    )

    @validates_schema
    def _sin_repetidos(self, datos, **kwargs):
        _rechazar_repetidos(datos.get("items") or [])

"""Esquemas de categorías, productos y variantes.

``stock_actual`` NO es un campo aceptado en ningún esquema: el stock solo cambia por
movimientos (el inicial, con ``stock_inicial`` al crear la variante).
"""

from __future__ import annotations

from marshmallow import ValidationError, fields, validate, validates_schema

from app.schemas import Dinero, EsquemaBase

PATRON_SKU = r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,63}$"
PATRON_CODIGO_BARRAS = r"^[A-Za-z0-9\-]{1,64}$"
MAX_STOCK = 1_000_000_000

_bool_estricto = {"truthy": {True}, "falsy": {False}}


def _sku():
    return fields.String(
        validate=validate.Regexp(
            PATRON_SKU,
            error="SKU inválido: letras, dígitos y . _ - / (máx. 64, empieza con letra o dígito).",
        )
    )


def _codigo_barras():
    return fields.String(
        allow_none=True,
        validate=validate.Regexp(PATRON_CODIGO_BARRAS, error="Código de barras inválido."),
    )


def _atributos():
    return fields.Dict(
        keys=fields.String(validate=validate.Length(min=1, max=30)),
        values=fields.String(validate=validate.Length(min=1, max=60)),
        allow_none=True,
        validate=validate.Length(max=10, error="Máximo 10 atributos."),
    )


def _al_menos_un_campo(datos):
    if not datos:
        raise ValidationError("Indicá al menos un campo a modificar.")


# ------------------------------------------------------------------ categorías
class CategoriaNuevaEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(min=1, max=80))
    descripcion = fields.String(allow_none=True, validate=validate.Length(max=255))


class CategoriaActualizarEsquema(EsquemaBase):
    nombre = fields.String(validate=validate.Length(min=1, max=80))
    descripcion = fields.String(allow_none=True, validate=validate.Length(max=255))
    activo = fields.Boolean(**_bool_estricto)

    @validates_schema
    def _validar(self, datos, **kwargs):
        _al_menos_un_campo(datos)


# ------------------------------------------------------------------ variantes
class VarianteNuevaEsquema(EsquemaBase):
    sku = _sku()
    codigo_barras = _codigo_barras()
    atributos = _atributos()
    precio_compra = Dinero(required=True)
    precio_venta = Dinero(required=True)
    stock_minimo = fields.Integer(
        strict=True, load_default=0, validate=validate.Range(0, MAX_STOCK)
    )
    stock_inicial = fields.Integer(
        strict=True, load_default=0, validate=validate.Range(0, MAX_STOCK)
    )

    @validates_schema
    def _validar(self, datos, **kwargs):
        if not datos.get("sku"):
            raise ValidationError({"sku": ["Obligatorio."]})


class VarianteActualizarEsquema(EsquemaBase):
    sku = _sku()
    codigo_barras = _codigo_barras()
    atributos = _atributos()
    precio_compra = Dinero()
    precio_venta = Dinero()
    stock_minimo = fields.Integer(strict=True, validate=validate.Range(0, MAX_STOCK))
    activo = fields.Boolean(**_bool_estricto)

    @validates_schema
    def _validar(self, datos, **kwargs):
        _al_menos_un_campo(datos)


# ------------------------------------------------------------------ productos
class ProductoNuevoEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(min=1, max=160))
    descripcion = fields.String(allow_none=True, validate=validate.Length(max=5000))
    categoria_id = fields.Integer(strict=True, allow_none=True)
    tiene_variantes = fields.Boolean(load_default=False, **_bool_estricto)
    variantes = fields.List(
        fields.Nested(VarianteNuevaEsquema),
        required=True,
        validate=validate.Length(min=1, max=100, error="Entre 1 y 100 variantes."),
    )

    @validates_schema
    def _validar(self, datos, **kwargs):
        variantes = datos.get("variantes") or []
        if not datos.get("tiene_variantes") and len(variantes) != 1:
            raise ValidationError(
                {"variantes": ["Un producto sin variantes debe tener exactamente una."]}
            )
        errores: dict[int, dict[str, list[str]]] = {}
        vistos_sku: dict[str, int] = {}
        vistos_codigo: dict[str, int] = {}
        for i, v in enumerate(variantes):
            sku = v.get("sku", "").upper()
            if sku in vistos_sku:
                errores.setdefault(i, {})["sku"] = ["SKU repetido dentro del mismo producto."]
            vistos_sku[sku] = i
            codigo = (v.get("codigo_barras") or "").upper()
            if codigo:
                if codigo in vistos_codigo:
                    errores.setdefault(i, {})["codigo_barras"] = ["Código repetido."]
                vistos_codigo[codigo] = i
            if datos.get("tiene_variantes") and not v.get("atributos"):
                errores.setdefault(i, {})["atributos"] = [
                    "Cada variante necesita atributos (por ejemplo talle y color)."
                ]
        if errores:
            raise ValidationError({"variantes": errores})


class ProductoActualizarEsquema(EsquemaBase):
    nombre = fields.String(validate=validate.Length(min=1, max=160))
    descripcion = fields.String(allow_none=True, validate=validate.Length(max=5000))
    categoria_id = fields.Integer(strict=True, allow_none=True)
    activo = fields.Boolean(**_bool_estricto)
    # Solo se permite pasar a "con variantes" (no al revés, para no ocultar variantes).
    tiene_variantes = fields.Boolean(
        truthy={True}, falsy=set(), error_messages={"invalid": "Solo puede activarse (true)."}
    )

    @validates_schema
    def _validar(self, datos, **kwargs):
        _al_menos_un_campo(datos)

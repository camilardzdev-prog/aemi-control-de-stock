"""Esquemas de ventas, proveedores y compras.

En ventas el cliente NO envía precios ni totales: se rechazan (campos desconocidos).
Opcionalmente envía ``total_esperado`` para detectar cambios de precio.
"""

from __future__ import annotations

from marshmallow import ValidationError, fields, validate, validates_schema

from app.models.venta import METODOS_PAGO
from app.schemas import Dinero, EsquemaBase
from app.schemas.catalogo import MAX_STOCK

_bool_estricto = {"truthy": {True}, "falsy": {False}}
MAX_ITEMS = 200


def _cantidad():
    return fields.Integer(
        strict=True,
        required=True,
        validate=validate.Range(min=1, max=MAX_STOCK, error="Entero mayor que cero."),
    )


def _sin_variantes_repetidas(items) -> None:
    vistos: set[int] = set()
    errores = {}
    for i, item in enumerate(items or []):
        if item["variante_id"] in vistos:
            errores[i] = {
                "variante_id": ["Variante repetida: sumá las cantidades en un solo ítem."]
            }
        vistos.add(item["variante_id"])
    if errores:
        raise ValidationError({"items": errores})


class _ItemConPresentacion(EsquemaBase):
    """``cantidad`` en unidades base, o ``presentacion_id`` + ``cantidad_presentacion``."""

    variante_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    cantidad = fields.Integer(
        strict=True, validate=validate.Range(min=1, max=MAX_STOCK, error="Entero mayor que cero.")
    )
    presentacion_id = fields.Integer(strict=True, validate=validate.Range(min=1))
    cantidad_presentacion = fields.Integer(
        strict=True, validate=validate.Range(min=1, max=MAX_STOCK, error="Entero mayor que cero.")
    )

    @validates_schema
    def _una_forma(self, datos, **kwargs):
        por_unidad = "cantidad" in datos
        por_bulto = "presentacion_id" in datos or "cantidad_presentacion" in datos
        if por_unidad == por_bulto:
            raise ValidationError(
                "Indicá la cantidad en unidades o la presentación y su cantidad (no ambas).",
                "cantidad",
            )
        if por_bulto and not ("presentacion_id" in datos and "cantidad_presentacion" in datos):
            raise ValidationError("Faltan la presentación o su cantidad.", "cantidad_presentacion")


# ------------------------------------------------------------------ ventas
class ItemVentaEsquema(_ItemConPresentacion):
    pass


class VentaNuevaEsquema(EsquemaBase):
    items = fields.List(
        fields.Nested(ItemVentaEsquema),
        required=True,
        validate=validate.Length(min=1, max=MAX_ITEMS, error=f"Entre 1 y {MAX_ITEMS} ítems."),
    )
    metodo_pago = fields.String(required=True, validate=validate.OneOf(METODOS_PAGO))
    descuento = Dinero(load_default=None)
    cliente_nombre = fields.String(allow_none=True, validate=validate.Length(max=120))
    cliente_id = fields.Integer(strict=True, allow_none=True, validate=validate.Range(min=1))
    lista_id = fields.Integer(strict=True, allow_none=True, validate=validate.Range(min=1))
    total_esperado = Dinero(load_default=None)

    @validates_schema
    def _validar(self, datos, **kwargs):
        _sin_variantes_repetidas(datos.get("items"))


class AnulacionEsquema(EsquemaBase):
    motivo = fields.String(
        required=True, validate=validate.Length(min=3, max=255, error="Entre 3 y 255 caracteres.")
    )


# ------------------------------------------------------------------ proveedores
class ProveedorEsquema(EsquemaBase):
    nombre_comercial = fields.String(required=True, validate=validate.Length(min=1, max=160))
    razon_social = fields.String(allow_none=True, validate=validate.Length(max=160))
    cuit = fields.String(allow_none=True, validate=validate.Length(max=20))
    telefono = fields.String(allow_none=True, validate=validate.Length(max=40))
    email = fields.String(allow_none=True, validate=validate.Length(max=190))
    direccion = fields.String(allow_none=True, validate=validate.Length(max=255))
    notas = fields.String(allow_none=True, validate=validate.Length(max=2000))


class ProveedorActualizarEsquema(ProveedorEsquema):
    nombre_comercial = fields.String(validate=validate.Length(min=1, max=160))
    activo = fields.Boolean(**_bool_estricto)

    @validates_schema
    def _al_menos_uno(self, datos, **kwargs):
        if not datos:
            raise ValidationError("Indicá al menos un campo a modificar.")


class AsociacionProductoEsquema(EsquemaBase):
    producto_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    codigo_proveedor = fields.String(allow_none=True, validate=validate.Length(max=64))


# ------------------------------------------------------------------ compras
class ItemCompraEsquema(_ItemConPresentacion):
    # Siempre por UNIDAD BASE (aunque se cargue por bulto): subtotal exacto, sin divisiones.
    costo_unitario = Dinero(required=True)


class CompraNuevaEsquema(EsquemaBase):
    proveedor_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))
    nro_comprobante = fields.String(allow_none=True, validate=validate.Length(min=1, max=50))
    notas = fields.String(allow_none=True, validate=validate.Length(max=500))
    actualizar_costos = fields.Boolean(load_default=False, **_bool_estricto)
    items = fields.List(
        fields.Nested(ItemCompraEsquema),
        required=True,
        validate=validate.Length(min=1, max=MAX_ITEMS, error=f"Entre 1 y {MAX_ITEMS} ítems."),
    )

    @validates_schema
    def _validar(self, datos, **kwargs):
        _sin_variantes_repetidas(datos.get("items"))

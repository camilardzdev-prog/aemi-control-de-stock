"""Esquemas de la operativa mayorista: clientes, listas de precios, presentaciones, pedidos,
cotización y cobros. Como en ventas, el cliente nunca envía precios: solo cantidades."""

from __future__ import annotations

from marshmallow import fields, validate, validates_schema

from app.models.mayorista import CONDICIONES_CLIENTE, FACTOR_MAXIMO, METODOS_COBRO
from app.models.venta import METODOS_PAGO
from app.schemas import Dinero, EsquemaBase
from app.schemas.catalogo import MAX_STOCK
from app.schemas.operaciones import MAX_ITEMS, ItemVentaEsquema, _sin_variantes_repetidas

_bool = {"truthy": {True}, "falsy": {False}}
_id = {"strict": True, "validate": validate.Range(min=1)}


def _texto(maximo: int, **extra):
    return fields.String(allow_none=True, validate=validate.Length(max=maximo), **extra)


def _items():
    return fields.List(
        fields.Nested(ItemVentaEsquema),
        required=True,
        validate=validate.Length(min=1, max=MAX_ITEMS, error=f"Entre 1 y {MAX_ITEMS} ítems."),
    )


# ------------------------------------------------------------------ clientes
class ClienteEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(min=1, max=160))
    razon_social = _texto(160)
    cuit = _texto(20)
    telefono = _texto(40)
    email = _texto(190)
    direccion = _texto(255)
    condicion = fields.String(load_default="contado", validate=validate.OneOf(CONDICIONES_CLIENTE))
    limite_credito = Dinero(allow_none=True, load_default=None)
    lista_precio_id = fields.Integer(allow_none=True, load_default=None, **_id)
    notas = _texto(2000)


class ClienteActualizarEsquema(ClienteEsquema):
    nombre = fields.String(validate=validate.Length(min=1, max=160))
    condicion = fields.String(validate=validate.OneOf(CONDICIONES_CLIENTE))
    limite_credito = Dinero(allow_none=True)
    lista_precio_id = fields.Integer(allow_none=True, **_id)
    activo = fields.Boolean(**_bool)


# ------------------------------------------------------------------ listas y escalas
class ListaEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(min=1, max=80))
    descripcion = _texto(255)


class ListaActualizarEsquema(ListaEsquema):
    nombre = fields.String(validate=validate.Length(min=1, max=80))
    activo = fields.Boolean(**_bool)


class EscalaEsquema(EsquemaBase):
    variante_id = fields.Integer(required=True, **_id)
    cantidad_minima = fields.Integer(
        strict=True, load_default=1, validate=validate.Range(min=1, max=MAX_STOCK)
    )
    precio = Dinero(required=True)


# ------------------------------------------------------------------ presentaciones
class PresentacionEsquema(EsquemaBase):
    nombre = fields.String(required=True, validate=validate.Length(min=1, max=60))
    factor = fields.Integer(
        strict=True,
        required=True,
        validate=validate.Range(min=2, max=FACTOR_MAXIMO, error="Entero entre 2 y 100000."),
    )
    codigo_barras = fields.String(
        allow_none=True, validate=validate.Regexp(r"^[A-Za-z0-9._\-/]{1,64}$")
    )


class PresentacionActualizarEsquema(EsquemaBase):
    nombre = fields.String(validate=validate.Length(min=1, max=60))
    codigo_barras = fields.String(
        allow_none=True, validate=validate.Regexp(r"^[A-Za-z0-9._\-/]{1,64}$")
    )
    activo = fields.Boolean(**_bool)


# ------------------------------------------------------------------ cotización y pedidos
class CotizacionEsquema(EsquemaBase):
    items = _items()
    cliente_id = fields.Integer(allow_none=True, **_id)
    lista_id = fields.Integer(allow_none=True, **_id)

    @validates_schema
    def _validar(self, datos, **kwargs):
        _sin_variantes_repetidas(datos.get("items"))


class PedidoNuevoEsquema(CotizacionEsquema):
    # Como en ventas: el subtotal que vio quien confirma; si cambió, 409 total_cambio.
    total_esperado = Dinero(load_default=None)
    valido_hasta = fields.Date(allow_none=True, load_default=None)
    reservar = fields.Boolean(load_default=False, **_bool)
    notas = _texto(500)


class ConvertirPedidoEsquema(EsquemaBase):
    metodo_pago = fields.String(required=True, validate=validate.OneOf(METODOS_PAGO))
    descuento = Dinero(load_default=None)
    # Obligatorio (con o sin ``recalcular``): nadie registra un importe que no aceptó.
    total_esperado = Dinero(
        required=True,
        error_messages={"required": "Falta el total que se le mostró a quien confirma."},
    )
    recalcular = fields.Boolean(load_default=False, **_bool)


class MotivoEsquema(EsquemaBase):
    motivo = fields.String(required=True, validate=validate.Length(min=3, max=255))


# ------------------------------------------------------------------ cobros
class ImputacionEsquema(EsquemaBase):
    venta_id = fields.Integer(required=True, **_id)
    importe = Dinero(required=True)


class CobroEsquema(EsquemaBase):
    cliente_id = fields.Integer(required=True, **_id)
    importe = Dinero(required=True)
    metodo_pago = fields.String(required=True, validate=validate.OneOf(METODOS_COBRO))
    referencia = _texto(80)
    notas = _texto(500)
    # Sin imputaciones: se aplica a las ventas más antiguas primero.
    imputaciones = fields.List(
        fields.Nested(ImputacionEsquema),
        load_default=None,
        validate=validate.Length(max=100, error="Máximo 100 ventas."),
    )

"""Validaciones del catálogo sin base de datos."""

from __future__ import annotations

from decimal import Decimal

import pytest
from marshmallow import ValidationError

from app.schemas import Dinero
from app.schemas.catalogo import ProductoNuevoEsquema
from app.services.catalogo import patron_like


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [(1500, "1500.00"), ("1500.5", "1500.50"), (19.99, "19.99"), ("0", "0.00"), ("1,25", "1.25")],
)
def test_dinero_valido(entrada, esperado):
    assert Dinero().deserialize(entrada) == Decimal(esperado)


@pytest.mark.parametrize(
    "entrada", ["10.999", -1, "abc", True, None, [], "NaN", "Infinity", "1e20"]
)
def test_dinero_invalido(entrada):
    with pytest.raises(ValidationError):
        Dinero(allow_none=False).deserialize(entrada)


def test_like_escapa_comodines():
    assert patron_like("50%_x") == r"%50\%\_x%"
    assert patron_like("AB", prefijo=True) == "AB%"


def test_producto_recorta_textos_y_rechaza_campos_desconocidos():
    datos = ProductoNuevoEsquema().load(
        {
            "nombre": "  Remera  ",
            "variantes": [{"sku": " R-1 ", "precio_compra": 1, "precio_venta": 2}],
        }
    )
    assert datos["nombre"] == "Remera" and datos["variantes"][0]["sku"] == "R-1"
    with pytest.raises(ValidationError) as exc:
        ProductoNuevoEsquema().load(
            {
                "nombre": "X",
                "variantes": [{"sku": "A", "precio_compra": 1, "precio_venta": 1}],
                "imagen_path": "/etc",
            }
        )
    assert "imagen_path" in exc.value.messages

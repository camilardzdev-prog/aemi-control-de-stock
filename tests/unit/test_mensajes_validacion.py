"""Los errores de validación se muestran tal cual en pantalla: tienen que estar en español."""

import pytest

from app.errors import ValidacionError
from app.schemas import cargar
from app.schemas.catalogo import CategoriaNuevaEsquema, ProductoNuevoEsquema
from app.schemas.operaciones import ProveedorEsquema, VentaNuevaEsquema


def _campos(esquema, datos) -> dict:
    with pytest.raises(ValidacionError) as exc:
        cargar(esquema, datos)
    return exc.value.details["campos"]


def test_textos_vacios_nulos_y_largos():
    assert _campos(CategoriaNuevaEsquema(), {}) == {"nombre": ["Obligatorio."]}
    assert _campos(ProveedorEsquema(), {"nombre_comercial": None}) == {
        "nombre_comercial": ["Obligatorio."]
    }
    assert _campos(CategoriaNuevaEsquema(), {"nombre": " "}) == {
        "nombre": ["Entre 1 y 80 caracteres."]
    }
    largo = {"nombre": "x", "descripcion": "x" * 256}
    assert _campos(CategoriaNuevaEsquema(), largo) == {"descripcion": ["Máximo 255 caracteres."]}


@pytest.mark.parametrize(
    ("stock", "mensaje"),
    [("2,5", "Debe ser un número entero."), (-3, "Debe estar entre 0 y 1000000000.")],
)
def test_stock_inicial(stock, mensaje):
    variante = {"sku": "A1", "precio_compra": "1", "precio_venta": "2", "stock_inicial": stock}
    campos = _campos(ProductoNuevoEsquema(), {"nombre": "Yerba", "variantes": [variante]})
    assert campos == {"variantes": {0: {"stock_inicial": [mensaje]}}}


def test_opciones_y_campos_desconocidos():
    item = {"variante_id": 1, "cantidad": 1}
    campos = _campos(
        VentaNuevaEsquema(), {"items": [item], "metodo_pago": "trueque", "precio": "1"}
    )
    assert campos == {"metodo_pago": ["Opción inválida."], "precio": ["Campo desconocido."]}

"""Campo Dinero: mismo criterio que el navegador (sin notación científica ni formatos raros)."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest
from marshmallow import ValidationError

from app import precision
from app.schemas import Dinero


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("1500.50", "1500.50"),
        ("1500,5", "1500.50"),
        ("1500.", "1500.00"),
        (" 12 ", "12.00"),
        ("0", "0.00"),
        (1500, "1500.00"),
        (1500.5, "1500.50"),
        (0.1, "0.10"),  # número JSON: por su valor decimal exacto
        ("999999999999.99", "999999999999.99"),
    ],
)
def test_importes_validos(valor, esperado):
    assert Dinero().deserialize(valor) == Decimal(esperado)


@pytest.mark.parametrize(
    "texto",
    [
        "1e3",
        "1E3",
        "1e-2",
        "2.5e2",
        "+5",
        "1_000",
        ".5",
        "1.500,50",
        "1,500.50",
        "0x10",
        "Infinity",
        "NaN",
        "-Infinity",
        "",
        " ",
        "doce",
        "１２",  # dígitos de ancho completo
        "١٢٣",  # dígitos arábigo-índicos
    ],
)
def test_textos_rechazados_como_en_el_navegador(texto):
    with pytest.raises(ValidationError) as exc:
        Dinero().deserialize(texto)
    assert "Importe inválido" in str(exc.value.messages)


@pytest.mark.parametrize(
    ("valor", "mensaje"),
    [
        ("-5", "negativo"),
        ("10.999", "2 decimales"),
        ("1000000000000.00", "demasiado grande"),
        (float("inf"), "inválido"),
        (float("nan"), "inválido"),
        (1e16, "demasiado grande"),
        (True, "numérico"),
        (None, "numérico"),
        ([1], "numérico"),
    ],
)
def test_otros_rechazos_con_su_motivo(valor, mensaje):
    with pytest.raises(ValidationError) as exc:
        Dinero().deserialize(valor) if valor is not None else Dinero()._deserialize(None, "x", {})
    assert mensaje in str(exc.value.messages)


def test_el_navegador_usa_el_mismo_tope_que_el_servidor():
    fuente = (
        Path(__file__).resolve().parents[2] / "app" / "static" / "js" / "core" / "decimal.js"
    ).read_text(encoding="utf-8")
    centavos = int(re.search(r"IMPORTE_MAXIMO_CENTAVOS = (\d+)n", fuente).group(1))
    assert Decimal(centavos) / 100 == precision.IMPORTE_MAXIMO

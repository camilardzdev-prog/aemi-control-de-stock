"""Redondeo comercial (ROUND_HALF_UP) y aritmética decimal exacta: casos borde."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import precision
from app.errors import ValidacionError
from app.services.informes import variacion_porcentual

D = Decimal


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("0.005", "0.01"),  # bancario daría 0.00
        ("0.015", "0.02"),
        ("0.125", "0.13"),  # bancario daría 0.12
        ("2.675", "2.68"),  # como float (2.675 -> 2.67499...) daría 2.67
        ("0.004", "0.00"),
        ("-0.005", "-0.01"),  # hacia arriba en valor absoluto
        ("-0.125", "-0.13"),
        ("999999999999.994", "999999999999.99"),
        ("1E+2", "100.00"),
    ],
)
def test_dinero_redondeo_comercial(entrada, esperado):
    assert precision.dinero(D(entrada)) == D(esperado)


def test_float_se_toma_por_su_representacion_decimal():
    assert precision.a_decimal(0.1) == D("0.1")
    assert precision.dinero(2.675) == D("2.68")
    assert precision.sumar([0.1, 0.2]) == D("0.30")  # en float: 0.30000000000000004


@pytest.mark.parametrize("valor", [True, False])
def test_booleanos_no_son_importes(valor):
    with pytest.raises(TypeError):
        precision.a_decimal(valor)


def test_texto_invalido():
    with pytest.raises(ValueError):
        precision.a_decimal("doce pesos")


@pytest.mark.parametrize(
    ("parte", "total", "esperado"),
    [
        ("0.98", "8.00", "12.3"),  # 12.25 -> 12.3 (bancario: 12.2)
        ("1", "3", "33.3"),
        ("2", "3", "66.7"),
        ("1", "8", "12.5"),
        ("-1", "8", "-12.5"),
        ("0", "5", "0.0"),
    ],
)
def test_porcentaje(parte, total, esperado):
    assert precision.porcentaje(D(parte), D(total)) == D(esperado)


def test_porcentaje_con_total_cero_es_none():
    assert precision.porcentaje(D("5"), D("0")) is None


def test_porcentaje_con_dos_decimales():
    assert precision.porcentaje(D("1"), D("3"), decimales=2) == D("33.33")


@pytest.mark.parametrize(
    ("total", "cantidad", "esperado"),
    [
        ("20.01", 2, "10.01"),
        ("10", 3, "3.33"),
        ("20", 3, "6.67"),
        ("0.01", 2, "0.01"),
        ("5", 0, "0.00"),
    ],
)
def test_promedio(total, cantidad, esperado):
    assert precision.promedio(D(total), cantidad) == D(esperado)


def test_variacion_porcentual_usa_redondeo_comercial():
    assert variacion_porcentual(D("112.25"), D("100")) == D("12.3")  # 12.25 -> 12.3
    assert variacion_porcentual(D("50"), D("0")) is None


def test_linea_y_suma_exactas_con_muchas_lineas():
    lineas = [precision.importe_linea(D("0.10"), 1) for _ in range(3)]
    assert precision.sumar(lineas) == D("0.30")
    centavos = [precision.importe_linea(D("0.01"), 1) for _ in range(200)]
    assert precision.sumar(centavos) == D("2.00")
    assert precision.importe_linea(D("1999.99"), 1000) == D("1999990.00")


def test_importe_maximo_exacto_y_excedido():
    assert precision.importe_linea(precision.IMPORTE_MAXIMO, 1) == precision.IMPORTE_MAXIMO
    with pytest.raises(ValidacionError) as exc:
        precision.importe_linea(precision.IMPORTE_MAXIMO, 2)
    assert exc.value.code == "importe_excedido"
    with pytest.raises(ValidacionError):
        precision.verificar_rango(precision.IMPORTE_MAXIMO + D("0.01"))
    assert precision.verificar_rango(-precision.IMPORTE_MAXIMO) == -precision.IMPORTE_MAXIMO


def test_no_queda_ningun_quantize_fuera_del_modulo():
    """Toda operación de redondeo pasa por app/precision.py (salvo la verificación de 2 decimales)."""
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2] / "app"
    fuera = [
        f"{p.relative_to(raiz)}:{n}"
        for p in raiz.rglob("*.py")
        if p.name != "precision.py"
        for n, linea in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if ".quantize(" in linea and "importe != importe.quantize" not in linea
    ]
    assert fuera == []

"""Planillas sin base de datos: protección contra fórmulas, lectura segura y encabezados."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import pytest
from marshmallow import ValidationError
from openpyxl import Workbook, load_workbook

from app.errors import ValidacionError
from app.services import importacion, planillas
from app.services.planillas import Columna

PELIGROSOS = [
    '=HYPERLINK("http://x")',
    "+cmd|' /C calc'!A0",
    "-2+3",
    "@SUM(A1:A2)",
    "\tTAB",
    "\rCR",
    "＝1+1",
]


@pytest.mark.parametrize("valor", PELIGROSOS)
def test_neutraliza_prefijos_peligrosos(valor):
    assert planillas.neutralizar(valor) == "'" + valor
    for original in (valor, "'" + valor, "''" + valor):  # al importar se recupera el texto exacto
        assert planillas.desneutralizar(planillas.neutralizar(original)) == original


@pytest.mark.parametrize("valor", ["Remera", "1500", "Producto -oferta", "a=b", "", "'90", "d'or"])
def test_no_altera_textos_normales(valor):
    assert planillas.neutralizar(valor) == valor
    assert planillas.desneutralizar(valor) == valor


COLUMNAS = [
    Columna("nombre", "Nombre"),
    Columna("precio", "Precio", dinero=True),
    Columna("cantidad", "Cantidad"),
]


def test_csv_protegido_y_con_bom():
    filas = [{"nombre": v, "precio": Decimal("10.50"), "cantidad": -3} for v in PELIGROSOS]
    contenido = planillas.a_csv(COLUMNAS, filas, separador=";")
    assert contenido.startswith("﻿".encode())
    import csv

    filas_leidas = list(
        csv.reader(io.StringIO(contenido.decode("utf-8-sig"), newline=""), delimiter=";")
    )
    assert filas_leidas[0] == ["Nombre", "Precio", "Cantidad"]
    assert len(filas_leidas) == len(PELIGROSOS) + 1
    for nombre, precio, cantidad in filas_leidas[1:]:
        assert nombre.startswith("'")  # cada texto peligroso queda neutralizado
        assert (precio, cantidad) == ("10.50", "-3")  # los números no se alteran


def test_xlsx_sin_formulas_y_con_numeros_reales():
    filas = [{"nombre": v, "precio": Decimal("1500.50"), "cantidad": 2} for v in PELIGROSOS]
    contenido = planillas.a_xlsx(COLUMNAS, filas, titulo_hoja="Prueba")
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        hoja = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in hoja and "<f " not in hoja  # ninguna fórmula en el archivo
    libro = load_workbook(io.BytesIO(contenido))
    ws = libro.active
    for fila in ws.iter_rows(min_row=2):
        assert fila[0].data_type == "s" and fila[0].value.startswith("'")
        assert fila[1].data_type == "n" and fila[1].value == 1500.5
        assert fila[1].number_format == planillas.FORMATO_DINERO


def test_leer_csv_con_punto_y_coma_y_bom():
    contenido = "﻿nombre;sku;precio_compra;precio_venta\nRemera;R-1;10,5;20\n\n".encode()
    tabla = planillas.leer(contenido, "productos.CSV")
    assert tabla.encabezados == ["nombre", "sku", "precio_compra", "precio_venta"]
    assert tabla.filas == [(2, ["Remera", "R-1", "10,5", "20"])]


def test_leer_csv_latin1():
    contenido = "nombre,sku,precio_compra,precio_venta\nPantalón,P-1,1,2\n".encode("cp1252")
    assert planillas.leer(contenido, "x.csv").filas[0][1][0] == "Pantalón"


def test_xlsx_formulas_no_se_evaluan():
    libro = Workbook()
    ws = libro.active
    ws.append(["nombre", "sku", "precio_compra", "precio_venta"])
    ws.append(["=1+1", "F-1", "=2*3", 10])
    buffer = io.BytesIO()
    libro.save(buffer)
    fila = planillas.leer(buffer.getvalue(), "x.xlsx").filas[0][1]
    assert fila[0] is None and fila[2] is None  # sin valor calculado: no se ejecuta nada


@pytest.mark.parametrize(
    ("contenido", "nombre", "mensaje"),
    [
        (b"", "x.csv", "vacío"),
        (b"nombre,sku\n", "x.csv", "no tiene filas"),
        (b"PK\x03\x04basura", "x.xlsx", "Excel"),
        (b"cualquier cosa", "x.pdf", "Formato"),
        (b"a,b\n1,2,3\n", "x.csv", "sin encabezado"),
    ],
)
def test_archivos_invalidos(contenido, nombre, mensaje):
    with pytest.raises(ValidacionError) as exc:
        planillas.leer(contenido, nombre)
    assert mensaje in exc.value.message


def test_zip_bomb_rechazado():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (planillas.MAX_DESCOMPRIMIDO + 1))
    assert len(buffer.getvalue()) < 1024 * 1024  # pequeño comprimido, enorme descomprimido
    with pytest.raises(ValidacionError) as exc:
        planillas.leer(buffer.getvalue(), "bomba.xlsx")
    assert "descomprimido" in exc.value.message


def test_limite_de_filas():
    filas = "\n".join(f"P{i},S{i},1,2" for i in range(planillas.MAX_FILAS_IMPORTACION + 1))
    with pytest.raises(ValidacionError):
        planillas.leer(f"nombre,sku,precio_compra,precio_venta\n{filas}".encode(), "x.csv")


# ------------------------------------------------------------------ encabezados y valores
def test_encabezados_con_acentos_mayusculas_y_alias():
    indices = importacion.mapear_encabezados(
        ["Nombre", "SKU", "Precio de compra", "Precio de Venta", "Categoría", "EAN"]
    )
    assert set(indices) == {
        "nombre",
        "sku",
        "precio_compra",
        "precio_venta",
        "categoria",
        "codigo_barras",
    }


def test_encabezados_invalidos():
    with pytest.raises(ValidacionError) as exc:
        importacion.mapear_encabezados(["nombre", "sku", "sku", "color favorito", "precio_venta"])
    detalles = exc.value.details
    assert detalles["faltantes"] == ["precio_compra"]
    assert detalles["repetidos"] == ["sku"] and detalles["desconocidos"] == ["color favorito"]
    for columna in ("precio_compra", "sku", "color favorito"):
        assert columna in exc.value.message


def test_atributos():
    assert importacion.parsear_atributos("Talle=M; color = Negro") == {
        "talle": "M",
        "color": "Negro",
    }
    for invalido in ("talle M", "talle=M; talle=L", "=M"):
        with pytest.raises(ValueError):
            importacion.parsear_atributos(invalido)


@pytest.mark.parametrize(
    "atributos",
    [
        {"talle": "M", "color": "Negro"},
        {"medida": "10; 20", "nota": "a=b"},
        {"ruta": "C:\\n\\;", "k=1": "x\\"},
        {"dos": "uno\ndos"},
    ],
)
def test_atributos_ida_y_vuelta(atributos):
    assert importacion.parsear_atributos(importacion.texto_atributos(atributos)) == atributos


@pytest.mark.parametrize(
    ("escrito", "importe"),
    [
        ("1.000,50", "1000.50"), ("1000,50", "1000.50"), ("1000.50", "1000.50"),
        ("1,000.50", "1000.50"), ("1.234.567,8", "1234567.80"), ("1000", "1000.00"),
        (1000.5, "1000.50"), (1000, "1000.00"),
    ],
)  # fmt: skip
def test_importes_de_una_planilla(escrito, importe):
    assert importacion.leer_importe(escrito) == Decimal(importe)


@pytest.mark.parametrize(
    ("escrito", "motivo"),
    [
        ("1.000", "escribí 1000, sin el punto"), ("1.250.000", "escribí 1250000"),
        ("1,000", "Importe inválido|Máximo 2 decimales"), ("1.5,50", "Importe inválido"),
        ("-1.000,50", "negativo"), ("1e3", "Importe inválido"), ("$ 100", "Importe inválido"),
    ],
)  # fmt: skip
def test_importes_que_no_se_adivinan(escrito, motivo):
    with pytest.raises(ValidationError, match=motivo):
        importacion.leer_importe(escrito)

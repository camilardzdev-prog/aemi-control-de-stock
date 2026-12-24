"""El catálogo exportado se importa sin editarlo: en la misma instalación no cambia nada y en
una nueva queda idéntico."""

from __future__ import annotations

import csv
import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, text

from app.extensions import db
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql
PWD = "frase segura del responsable 2026"
FORMATOS = {
    "xlsx": "formato=xlsx",
    "csv": "formato=csv",
    "csv con punto y coma": "formato=csv&separador=;",
}

PRODUCTOS = [
    {
        "nombre": "Ñandú de peluche «Pingüino», 5½ cm",
        "descripcion": "Con coma, punto y coma; y \"comillas\"\nen dos renglones",
        "variantes": [
            {"sku": "00123", "codigo_barras": "0077912345", "precio_compra": "1000.50",
             "precio_venta": "999999999999.99", "stock_minimo": 3, "stock_inicial": 1500},
        ],
    },
    {
        "nombre": "Remera básica",
        "tiene_variantes": True,
        "variantes": [
            {"sku": f"REM/{talle}", "atributos": {"talle": talle, "color": "Azul; marino = \\noche"},
             "precio_compra": "0.10", "precio_venta": "0", "stock_inicial": 7}
            for talle in ("S", "M")
        ],
    },
    {
        "nombre": "=SUMA(A1:A2)",
        "descripcion": "-20 % por cantidad",
        "variantes": [{"sku": "F-1", "precio_compra": "1", "precio_venta": "2"}],
    },
    {
        "nombre": "'+ya tenía apóstrofo",
        "variantes": [{"sku": "F-2", "precio_compra": "1", "precio_venta": "1500"}],
    },
]  # fmt: skip


@pytest.fixture
def abrir(entorno_limpio, monkeypatch, secret_fuerte):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    apps = []

    def _abrir(url) -> Navegador:
        apps.append(crear_app(url))
        nav = Navegador(apps[-1])
        assert nav.login("admin@example.com", PWD).status_code == 200
        return nav

    yield _abrir
    for app in apps:
        with app.app_context():
            db.engine.dispose()


@pytest.fixture(scope="module")
def origen(url_base_temporal):
    preparar_cuentas(url_base_temporal, password_admin=PWD, password_empleado=PWD + " b")
    return url_base_temporal


def _exportar(nav, formato) -> bytes:
    r = nav.get(f"/api/v1/exportaciones/productos?{FORMATOS[formato]}")
    assert r.status_code == 200, r.get_json()
    return r.data


def _revisar(nav, contenido, formato):
    archivo = {"archivo": (io.BytesIO(contenido), f"catalogo.{formato[:4].strip()}")}
    r = nav.subir("/api/v1/importaciones", {**archivo, "crear_categorias": "1"})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["data"]


def _importar(nav, contenido, formato):
    previa = _revisar(nav, contenido, formato)
    archivo = {"archivo": (io.BytesIO(contenido), f"catalogo.{formato[:4].strip()}")}
    ruta = f"/api/v1/importaciones/{previa['importacion']['id']}/confirmar"
    return previa, nav.subir(ruta, {**archivo, "crear_categorias": "1"})


def _foto(url) -> list[tuple]:
    """Todo lo que se guarda de cada variante, y cuántos movimientos tiene."""
    motor = create_engine(url)
    with motor.connect() as c:
        filas = c.execute(text(
            "SELECT p.nombre, p.descripcion, p.tiene_variantes, k.nombre, v.sku, v.codigo_barras, "
            "CAST(v.atributos AS CHAR), v.precio_compra, v.precio_venta, v.stock_minimo, v.stock_actual, "
            "(SELECT COUNT(*) FROM movimientos_stock m WHERE m.variante_id = v.id) "
            "FROM variantes v JOIN productos p ON p.id = v.producto_id "
            "LEFT JOIN categorias k ON k.id = p.categoria_id ORDER BY v.sku"
        )).all()  # fmt: skip
    motor.dispose()
    return [tuple(f) for f in filas]


def test_preparar_catalogo(origen, abrir):
    nav = abrir(origen)
    r = nav.post("/api/v1/categorias", {"nombre": "Niñez & Más"})
    for n, producto in enumerate(PRODUCTOS):
        cuerpo = {**producto, "categoria_id": r.get_json()["data"]["id"] if n < 2 else None}
        creado = nav.post("/api/v1/productos", cuerpo)
        assert creado.status_code == 201, creado.get_json()


@pytest.mark.parametrize("formato", FORMATOS)
def test_reimportar_lo_mismo_no_cambia_nada(origen, abrir, formato):
    nav = abrir(origen)
    antes = _foto(origen)
    previa, r = _importar(nav, _exportar(nav, formato), formato)
    assert previa["errores"] == []
    assert (previa["filas_total"], previa["filas_sin_cambios"]) == (5, 5)
    assert (previa["filas_validas"], previa["filas_con_error"]) == (0, 0)
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "nada_para_importar"
    assert _foto(origen) == antes


def test_importar_en_una_instalacion_nueva(origen, url_otra_base, abrir):
    preparar_cuentas(url_otra_base, password_admin=PWD, password_empleado=PWD + " b")
    nav, nueva = abrir(origen), abrir(url_otra_base)
    contenido = _exportar(nav, "xlsx")
    previa, r = _importar(nueva, contenido, "xlsx")
    assert previa["errores"] == [] and r.status_code == 200, (previa["errores"], r.get_json())
    assert previa["precios_en_cero"] == 2
    assert _foto(url_otra_base) == _foto(origen)
    # Y lo que exporta la nueva es lo mismo, también en CSV.
    for formato in ("csv", "csv con punto y coma"):
        assert _exportar(nueva, formato) == _exportar(nav, formato)


def test_lo_que_cambio_se_informa_y_no_se_toca(origen, abrir):
    nav = abrir(origen)
    antes = _foto(origen)
    filas = list(csv.reader(io.StringIO(_exportar(nav, "csv").decode("utf-8-sig"), newline="")))
    columna = filas[0].index("precio_venta")
    fila = next(f for f in filas if f[1] == "F-1")
    fila[columna] = "3"
    nuevo = ["Nuevo", "N-1", "1.000,50", "1000,50", "", "", "", "", "0", "4"]
    ambiguo = ["Ambiguo", "N-2", "1", "1.000", "", "", "", "", "0", "0"]
    salida = io.StringIO()
    csv.writer(salida).writerows([*filas, nuevo, ambiguo])
    d = _revisar(nav, salida.getvalue().encode(), "csv")
    assert (d["filas_sin_cambios"], d["filas_validas"], d["filas_con_error"]) == (4, 1, 2)
    por_columna = {(e["columna"], e["mensaje"]) for e in d["errores"]}
    assert por_columna == {
        ("sku", "Ya existe en el sistema con otro dato en: precio_venta. "
                "La importación no modifica productos existentes."),
        ("precio_venta", "Importe inválido: escribí 1000, sin el punto de los miles."),
    }  # fmt: skip
    [muestra] = d["muestra"]
    assert muestra["variantes"][0]["precio_compra"] == "1000.50"
    assert muestra["variantes"][0]["precio_venta"] == "1000.50"
    assert _foto(origen) == antes


def test_las_columnas_son_las_de_la_plantilla(origen, abrir):
    nav = abrir(origen)
    plantilla = nav.get("/api/v1/importaciones/plantilla?formato=xlsx").data
    esperadas = [c.value for c in load_workbook(io.BytesIO(plantilla))["Productos"][1]]
    exportadas = [
        c.value for c in load_workbook(io.BytesIO(_exportar(nav, "xlsx")))["Productos"][1]
    ]
    # El stock de una exportación es el actual: en un producto nuevo entra como inicial.
    assert exportadas == [c.replace("stock_inicial", "stock_actual") for c in esperadas]

"""Contra MySQL 8 real: importación (vista previa, errores por fila, confirmación,
nunca modifica existentes) y exportación protegida contra fórmulas."""

from __future__ import annotations

import csv
import io
import zipfile

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
ENCABEZADOS = "nombre,sku,precio_compra,precio_venta,categoria,atributos,stock_minimo,stock_inicial,codigo_barras"


@pytest.fixture(scope="module")
def engine_directo(url_base_temporal):
    eng = create_engine(
        url_base_temporal,
        isolation_level="READ COMMITTED",
        connect_args=engine_options()["connect_args"],
    )
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def cuentas(url_base_temporal):
    return preparar_cuentas(
        url_base_temporal, password_admin=PWD_ADMIN, password_empleado=PWD_EMPLEADO
    )


@pytest.fixture
def app_pl(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_pl):
    nav = Navegador(app_pl)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_pl):
    nav = Navegador(app_pl)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _cuenta(engine, tabla, where=""):
    with engine.connect() as c:
        return c.execute(text(f"SELECT COUNT(*) FROM {tabla} {where}")).scalar()


def _csv(*lineas) -> bytes:
    return ("\n".join([ENCABEZADOS, *lineas]) + "\n").encode()


def _previa(nav, contenido, nombre="productos.csv", **banderas):
    return nav.subir(
        "/api/v1/importaciones", {"archivo": (io.BytesIO(contenido), nombre), **banderas}
    )


def _confirmar(nav, importacion_id, contenido, nombre="productos.csv", **banderas):
    return nav.subir(
        f"/api/v1/importaciones/{importacion_id}/confirmar",
        {"archivo": (io.BytesIO(contenido), nombre), **banderas},
    )


VALIDO = _csv(
    "Remera Lisa,IMP-REM-S,1000,2000,Remeras,talle=S,2,5,",
    "Remera Lisa,IMP-REM-M,1000,2000,Remeras,talle=M,2,7,7791234567890",
    "Gorra Clásica,IMP-GOR-1,500.5,999.99,Accesorios,,1,3,",
)


# ------------------------------------------------------------------ plantilla y permisos
def test_plantilla_descargable(admin):
    r = admin.get("/api/v1/importaciones/plantilla?formato=xlsx")
    assert r.status_code == 200 and r.headers["Content-Disposition"].startswith("attachment")
    libro = load_workbook(io.BytesIO(r.data))
    assert [c.value for c in libro["Productos"][1]][:4] == [
        "nombre",
        "sku",
        "precio_compra",
        "precio_venta",
    ]
    assert "Instrucciones" in libro.sheetnames
    r = admin.get("/api/v1/importaciones/plantilla?formato=csv")
    assert r.data.decode("utf-8-sig").startswith("nombre,sku,precio_compra,precio_venta")


@pytest.mark.parametrize(
    ("metodo", "url"),
    [
        ("get", "/api/v1/importaciones/plantilla"),
        ("get", "/api/v1/importaciones"),
        ("subir", "/api/v1/importaciones"),
        ("get", "/api/v1/exportaciones/inventario"),
    ],
)
def test_empleado_no_importa_ni_exporta(empleado, metodo, url):
    r = (
        empleado.get(url)
        if metodo == "get"
        else empleado.subir(url, {"archivo": (io.BytesIO(VALIDO), "x.csv")})
    )
    assert r.status_code == 403


# ------------------------------------------------------------------ vista previa
def test_vista_previa_no_crea_nada(admin, engine_directo):
    antes = (
        _cuenta(engine_directo, "productos"),
        _cuenta(engine_directo, "categorias"),
        _cuenta(engine_directo, "movimientos_stock"),
    )
    r = _previa(admin, VALIDO, crear_categorias="1")
    assert r.status_code == 201, r.get_json()
    d = r.get_json()["data"]
    assert (d["filas_total"], d["filas_validas"], d["filas_con_error"]) == (3, 3, 0)
    assert (d["productos_a_crear"], d["variantes_a_crear"], d["unidades_iniciales"]) == (2, 3, 15)
    assert d["categorias_a_crear"] == ["Accesorios", "Remeras"]
    assert d["errores"] == [] and d["importacion"]["estado"] == "previsualizada"
    assert d["muestra"][0]["nombre"] == "Remera Lisa" and len(d["muestra"][0]["variantes"]) == 2
    despues = (
        _cuenta(engine_directo, "productos"),
        _cuenta(engine_directo, "categorias"),
        _cuenta(engine_directo, "movimientos_stock"),
    )
    assert despues == antes


def test_errores_por_fila(admin, engine_directo):
    contenido = _csv(
        "Bueno,ERR-OK,10,20,,,0,0,",  # fila 2: válida
        ",ERR-1,10,20,,,0,0,",  # 3: sin nombre
        "Precio Malo,ERR-2,10.999,20,,,0,0,",  # 4: 3 decimales
        "Stock Malo,ERR-3,10,20,,,0,-4,",  # 5: stock negativo
        "SKU Repetido,ERR-OK,10,20,,,0,0,",  # 6: SKU repetido en el archivo
        "Sin Categoria,ERR-5,10,20,Inexistente,,0,0,",  # 7: categoría no existe (sin crear)
        "Variante,ERR-6,10,20,,talle=S,0,0,",  # 8 y 9: variantes, la 9 sin atributos
        "Variante,ERR-7,10,20,,,0,0,",
        "Formato SKU,con espacio,10,20,,,0,0,",  # 10
    )
    d = _previa(admin, contenido).get_json()["data"]
    por_fila = {}
    for e in d["errores"]:
        por_fila.setdefault(e["fila"], set()).add(e["columna"])
    assert por_fila == {
        3: {"nombre"},
        4: {"precio_compra"},
        5: {"stock_inicial"},
        6: {"sku"},
        7: {"categoria"},
        8: {None},
        9: {"atributos"},
        10: {"sku"},
    }
    assert d["filas_validas"] == 1 and d["productos_a_crear"] == 1
    assert _cuenta(engine_directo, "productos") == 0


def test_encabezados_invalidos_rechazan_el_archivo(admin):
    r = _previa(admin, b"nombre,sku,precio,columna_rara\nA,B,1,x\n")
    assert r.status_code == 422
    error = r.get_json()["error"]
    assert error["code"] == "encabezados_invalidos"
    assert error["details"]["faltantes"] == ["precio_compra"] and error["details"][
        "desconocidos"
    ] == ["columna_rara"]


def test_formulas_de_excel_no_se_ejecutan(admin):
    libro = Workbook()
    ws = libro.active
    ws.append(["nombre", "sku", "precio_compra", "precio_venta"])
    ws.append(['=WEBSERVICE("http://ejemplo.invalid")', "XL-1", 10, 20])
    buffer = io.BytesIO()
    libro.save(buffer)
    d = _previa(admin, buffer.getvalue(), "formulas.xlsx").get_json()["data"]
    assert (
        d["filas_validas"] == 0 and d["errores"][0]["columna"] == "nombre"
    )  # la fórmula no produjo valor


# ------------------------------------------------------------------ confirmación
def test_confirmar_con_errores_no_importa_nada(admin, engine_directo):
    contenido = _csv("Valido Uno,CE-1,10,20,,,0,1,", "Invalido,CE-2,abc,20,,,0,0,")
    importacion_id = _previa(admin, contenido).get_json()["data"]["importacion"]["id"]
    r = _confirmar(admin, importacion_id, contenido)
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "importacion_con_errores"
    assert _cuenta(engine_directo, "productos") == 0


def test_confirmar_importa_todo_con_trazabilidad(admin, cuentas, engine_directo):
    importacion_id = _previa(admin, VALIDO, crear_categorias="1").get_json()["data"]["importacion"][
        "id"
    ]
    r = _confirmar(admin, importacion_id, VALIDO, crear_categorias="1")
    assert r.status_code == 200, r.get_json()
    d = r.get_json()["data"]
    assert (d["productos_creados"], d["variantes_creadas"], d["unidades_iniciales"]) == (2, 3, 15)
    assert sorted(d["categorias_creadas"]) == ["Accesorios", "Remeras"]
    assert d["importacion"]["estado"] == "confirmada"

    with engine_directo.connect() as c:
        variantes = dict(c.execute(text("SELECT sku, stock_actual FROM variantes")).all())
        movimientos = c.execute(
            text(
                "SELECT tipo, referencia_tipo, referencia_id, usuario_id, motivo FROM movimientos_stock"
            )
        ).all()
        remera = c.execute(
            text("SELECT tiene_variantes FROM productos WHERE nombre='Remera Lisa'")
        ).scalar()
        precio = c.execute(
            text("SELECT precio_compra FROM variantes WHERE sku='IMP-GOR-1'")
        ).scalar()
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}
    assert variantes == {"IMP-REM-S": 5, "IMP-REM-M": 7, "IMP-GOR-1": 3}
    assert remera == 1 and str(precio) == "500.50"
    assert {(m.tipo, m.referencia_tipo, m.referencia_id, m.usuario_id) for m in movimientos} == {
        ("stock_inicial", "importacion", importacion_id, cuentas["admin"])
    }
    assert all(f"importación #{importacion_id}" in m.motivo for m in movimientos)
    assert _cuenta(engine_directo, "auditoria", "WHERE accion='importacion.confirmar'") == 1


def test_no_se_confirma_dos_veces_ni_se_reimporta(admin, engine_directo):
    confirmada = _cuenta(engine_directo, "importaciones", "WHERE estado='confirmada'")
    assert confirmada == 1
    ultima = admin.get("/api/v1/importaciones").get_json()["data"]
    id_confirmada = next(i["id"] for i in ultima if i["estado"] == "confirmada")
    assert _confirmar(admin, id_confirmada, VALIDO, crear_categorias="1").status_code == 409

    d = _previa(admin, VALIDO, crear_categorias="1").get_json()["data"]
    assert d["archivo_ya_importado"] is True
    r = _confirmar(admin, d["importacion"]["id"], VALIDO, crear_categorias="1")
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "archivo_ya_importado"


def test_nunca_modifica_existentes(admin, engine_directo):
    contenido = _csv(
        "Remera Lisa,NUEVO-1,1,1,Remeras,talle=XL,0,99,",  # nombre ya existe
        "Otro Producto,IMP-REM-S,1,1,,,0,99,",  # SKU ya existe
        "Tercero,NUEVO-3,1,1,,,0,0,7791234567890",  # código de barras ya existe
    )
    d = _previa(admin, contenido).get_json()["data"]
    assert d["filas_validas"] == 0
    columnas = {e["fila"]: e["columna"] for e in d["errores"]}
    assert columnas == {2: "nombre", 3: "sku", 4: "codigo_barras"}
    assert _cuenta(engine_directo, "variantes", "WHERE sku='IMP-REM-S' AND stock_actual=5") == 1


def test_omitir_filas_con_error_y_archivo_distinto(admin, engine_directo):
    contenido = _csv("Parcial Bueno,PAR-1,10,20,,,0,2,", "Parcial Malo,PAR-2,10,-20,,,0,0,")
    importacion_id = _previa(admin, contenido).get_json()["data"]["importacion"]["id"]
    otro = _csv("Parcial Bueno,PAR-1,10,20,,,0,3,", "Parcial Malo,PAR-2,10,-20,,,0,0,")
    r = _confirmar(admin, importacion_id, otro, omitir_filas_con_error="1")
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "archivo_distinto"
    r = _confirmar(admin, importacion_id, contenido, omitir_filas_con_error="1")
    assert r.status_code == 200
    assert (r.get_json()["data"]["productos_creados"], r.get_json()["data"]["filas_omitidas"]) == (
        1,
        1,
    )
    assert _cuenta(engine_directo, "productos", "WHERE nombre LIKE 'Parcial%'") == 1


def test_descartar(admin):
    importacion_id = _previa(admin, _csv("Descartable,DES-1,1,2,,,0,0,")).get_json()["data"][
        "importacion"
    ]["id"]
    assert (
        admin.post(
            f"/api/v1/importaciones/{importacion_id}/descartar", {}, idempotente=False
        ).status_code
        == 200
    )
    assert (
        _confirmar(admin, importacion_id, _csv("Descartable,DES-1,1,2,,,0,0,")).status_code == 409
    )


# ------------------------------------------------------------------ exportación
def test_exportaciones_protegidas_contra_formulas(admin, engine_directo):
    for nombre, sku in (
        ('=HYPERLINK("http://x","clic")', "EXP-1"),
        ("+cmd|' /C calc'!A0", "EXP-2"),
        ("@SUMA(1;2)", "EXP-3"),
    ):
        r = admin.post(
            "/api/v1/productos",
            {"nombre": nombre, "variantes": [{"sku": sku, "precio_compra": 1, "precio_venta": 2}]},
        )
        assert r.status_code == 201
    r = admin.get("/api/v1/exportaciones/productos?formato=csv&separador=;")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv")
    filas = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig")), delimiter=";"))
    nombres = {f[0] for f in filas[1:]}
    assert {'\'=HYPERLINK("http://x","clic")', "'+cmd|' /C calc'!A0", "'@SUMA(1;2)"} <= nombres
    assert not any(n.startswith(("=", "+", "@", "-")) for n in nombres)

    r = admin.get("/api/v1/exportaciones/productos?formato=xlsx")
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        assert "<f>" not in z.read("xl/worksheets/sheet1.xml").decode()
    ws = load_workbook(io.BytesIO(r.data))["Productos"]
    valores = [c.value for c in ws["A"][1:]]
    assert all(not str(v).startswith(("=", "+", "@")) for v in valores)


@pytest.mark.parametrize(
    "informe",
    ["inventario", "movimientos", "ventas", "mas-vendidos", "valor-inventario", "productos"],
)
@pytest.mark.parametrize("formato", ["xlsx", "csv"])
def test_cada_informe_se_exporta(admin, informe, formato):
    r = admin.get(f"/api/v1/exportaciones/{informe}?formato={formato}")
    assert r.status_code == 200, r.data[:300]
    assert r.headers["Content-Disposition"].startswith(f'attachment; filename="aemi_{informe}_')
    assert r.headers["Cache-Control"] == "no-store"
    if formato == "xlsx":
        assert load_workbook(io.BytesIO(r.data)).sheetnames[-1] == "Información"


def test_exportacion_coincide_con_los_datos(admin, engine_directo):
    r = admin.get("/api/v1/exportaciones/inventario?formato=csv")
    filas = list(csv.DictReader(io.StringIO(r.data.decode("utf-8-sig"))))
    total_csv = sum(int(f["Stock"]) for f in filas)
    with engine_directo.connect() as c:
        total_bd = c.execute(
            text(
                "SELECT SUM(v.stock_actual) FROM variantes v JOIN productos p ON p.id=v.producto_id "
                "WHERE v.activo=1 AND p.activo=1"
            )
        ).scalar()
    assert total_csv == int(total_bd) and "Precio de compra" in filas[0]

    movimientos = list(
        csv.DictReader(
            io.StringIO(
                admin.get(
                    "/api/v1/exportaciones/movimientos?formato=csv&tipo=stock_inicial"
                ).data.decode("utf-8-sig")
            )
        )
    )
    assert len(movimientos) == _cuenta(
        engine_directo, "movimientos_stock", "WHERE tipo='stock_inicial'"
    )
    assert all(m["Tipo"] == "Stock inicial" and m["Usuario"] for m in movimientos)
    assert _cuenta(engine_directo, "auditoria", "WHERE accion='exportacion.generar'") >= 14


def test_parametros_de_exportacion_invalidos(admin):
    assert admin.get("/api/v1/exportaciones/inventario?formato=pdf").status_code == 422
    assert admin.get("/api/v1/exportaciones/inventario?separador=|").status_code == 422
    assert admin.get("/api/v1/exportaciones/secreto").status_code == 404


# ------------------------------------------------------------------ mismo criterio que MySQL
def test_vista_previa_y_confirmacion_comparan_igual_que_la_base(admin, engine_directo):
    r = admin.post("/api/v1/categorias", {"nombre": "Bazar"})
    assert r.status_code == 201, r.get_json()
    bazar = r.get_json()["data"]["id"]
    r = admin.post(
        "/api/v1/productos",
        {
            "nombre": "Café molido",
            "variantes": [{"sku": "ACE-CAFE", "precio_compra": "1", "precio_venta": "2"}],
        },
    )
    variante = r.get_json()["data"]["variantes"][0]["id"]
    r = admin.post(
        f"/api/v1/variantes/{variante}/presentaciones",
        {"nombre": "Caja", "factor": 12, "codigo_barras": "BULTO-ACE-1"},
    )
    assert r.status_code == 201, r.get_json()

    contenido = _csv(
        "Olla,ACE-1,1,2,Bazár,,0,0,",  # existe como Bazar: se usa esa, no se crea otra
        "Taza,ACE-2,1,2,Librería,,0,0,",
        "Lápiz,ACE-3,1,2,LIBRERIA,,0,0,",  # la misma categoría nueva, escrita distinto
        "cafe MOLIDO,ACE-4,1,2,,,0,0,",  # ya existe como Café molido
        "Pava,ACE-5,1,2,,,0,0,bulto-ace-1",  # código de un bulto
        "Jarrón,ACE-6,1,2,,color=Rojo,0,0,",
        "Jarron,ACE-7,1,2,,color=Azul,0,0,",  # mismo producto: dos variantes
        "Sartén,ace-8,1,2,,,0,0,",
        "Sarten grande,ACE-8,1,2,,,0,0,",
    )
    previa = _previa(admin, contenido, crear_categorias="1")
    assert previa.status_code in (200, 201), previa.get_json()
    d = previa.get_json()["data"]
    assert d["categorias_a_crear"] == ["Librería"]
    errores = {(e["fila"], e["columna"]) for e in d["errores"]}
    assert errores == {(5, "nombre"), (6, "codigo_barras"), (10, "sku")}
    assert any("presentación" in e["mensaje"] for e in d["errores"])
    assert (d["productos_a_crear"], d["variantes_a_crear"]) == (5, 6)

    r = _confirmar(
        admin, d["importacion"]["id"], contenido, crear_categorias="1", omitir_filas_con_error="1"
    )
    assert r.status_code == 200, r.get_json()
    final = r.get_json()["data"]
    assert (final["productos_creados"], final["variantes_creadas"]) == (5, 6)
    assert final["categorias_creadas"] == ["Librería"]
    with engine_directo.connect() as c:
        olla = c.scalar(text("SELECT categoria_id FROM productos WHERE nombre = 'Olla'"))
        libreria = c.scalars(
            text("SELECT COUNT(*) FROM productos p JOIN categorias k ON k.id = p.categoria_id "
                 "WHERE k.nombre = 'Librería'")
        ).one()  # fmt: skip
    assert olla == bazar and libreria == 2

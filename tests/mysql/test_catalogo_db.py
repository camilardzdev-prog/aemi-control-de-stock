"""Etapa 5 contra MySQL 8 real: categorías, productos, variantes, stock inicial como
movimiento, búsqueda/filtros, desactivación, imágenes seguras y ocultamiento de costos."""

from __future__ import annotations

import io
import uuid
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import create_engine, text

from app.config import engine_options
from app.extensions import db
from app.services import conciliacion
from tests.mysql.ayudantes import Navegador, crear_app, preparar_cuentas

pytestmark = pytest.mark.mysql

PWD_ADMIN = "frase segura del responsable 2026"
PWD_EMPLEADO = "caja registradora segura 2026"
CLAVES_DE_COSTO = {"precio_compra", "margen", "margen_porcentaje"}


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
def app_cat(url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    app = crear_app(url_base_temporal)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def admin(app_cat):
    nav = Navegador(app_cat)
    assert nav.login("admin@example.com", PWD_ADMIN).status_code == 200
    return nav


@pytest.fixture
def empleado(app_cat):
    nav = Navegador(app_cat)
    assert nav.login("empleado@example.com", PWD_EMPLEADO).status_code == 200
    return nav


def _uno(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).scalar()


def _claves_recursivas(valor) -> set[str]:
    if isinstance(valor, dict):
        return set(valor) | set().union(*(_claves_recursivas(v) for v in valor.values()))
    if isinstance(valor, list):
        return set().union(*(_claves_recursivas(v) for v in valor)) if valor else set()
    return set()


def _producto_simple(nombre="Remera Básica", sku=None, stock_inicial=10, **extra):
    return {
        "nombre": nombre,
        "variantes": [
            {
                "sku": sku or f"SKU-{uuid.uuid4().hex[:8]}",
                "precio_compra": "1500.00",
                "precio_venta": 2999.9,
                "stock_minimo": 3,
                "stock_inicial": stock_inicial,
            }
        ],
        **extra,
    }


def _imagen(formato="PNG", tamano=(64, 48), exif=None) -> bytes:
    buffer = io.BytesIO()
    imagen = Image.new("RGB", tamano, (182, 138, 230))
    opciones = {"exif": exif} if exif else {}
    imagen.save(buffer, formato, **opciones)
    return buffer.getvalue()


# ------------------------------------------------------------------ categorías
def test_categorias_alta_duplicado_y_permisos(admin, empleado, engine_directo):
    r = admin.post("/api/v1/categorias", {"nombre": "Remeras", "descripcion": "Algodón"})
    assert r.status_code == 201 and r.get_json()["data"]["productos_activos"] == 0

    r = admin.post("/api/v1/categorias", {"nombre": "  REMERAS "})  # mismo nombre, otra forma
    assert r.status_code == 422 and "nombre" in r.get_json()["error"]["details"]["campos"]

    assert empleado.post("/api/v1/categorias", {"nombre": "Otra"}).status_code == 403
    listado = empleado.get("/api/v1/categorias").get_json()
    assert [c["nombre"] for c in listado["data"]] == ["Remeras"]


# ------------------------------------------------------------------ productos
def test_producto_con_stock_inicial_genera_movimiento(admin, cuentas, engine_directo):
    categoria = _uno(engine_directo, "SELECT id FROM categorias WHERE nombre='Remeras'")
    r = admin.post("/api/v1/productos", _producto_simple(sku="REM-BAS-001", categoria_id=categoria))
    assert r.status_code == 201, r.get_json()
    producto = r.get_json()["data"]
    variante = producto["variantes"][0]
    assert variante["stock_actual"] == 10 and producto["stock_total"] == 10
    assert variante["precio_venta"] == "2999.90" and variante["precio_compra"] == "1500.00"
    assert producto["categoria"]["nombre"] == "Remeras"

    with engine_directo.connect() as c:
        mov = c.execute(
            text(
                "SELECT tipo, signo, cantidad, stock_anterior, stock_posterior, usuario_id "
                "FROM movimientos_stock WHERE variante_id = :v"
            ),
            {"v": variante["id"]},
        ).all()
        assert [tuple(m) for m in mov] == [("stock_inicial", 1, 10, 0, 10, cuentas["admin"])]
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}
    assert _uno(engine_directo, "SELECT COUNT(*) FROM auditoria WHERE accion='producto.crear'") == 1


def test_producto_con_variantes_y_stock_cero_sin_movimiento(admin, engine_directo):
    cuerpo = {
        "nombre": "Pantalón Negro",
        "tiene_variantes": True,
        "variantes": [
            {
                "sku": "PAN-NEG-M",
                "atributos": {"Talle": "M", "Color": "Negro"},
                "precio_compra": 8000,
                "precio_venta": 15000,
                "stock_inicial": 0,
            },
            {
                "sku": "PAN-NEG-L",
                "atributos": {"talle": "L", "color": "Negro"},
                "precio_compra": 8000,
                "precio_venta": 15000,
                "stock_inicial": 5,
                "codigo_barras": "7790001112223",
            },
        ],
    }
    r = admin.post("/api/v1/productos", cuerpo)
    assert r.status_code == 201, r.get_json()
    variantes = r.get_json()["data"]["variantes"]
    assert variantes[0]["atributos"] == {"color": "Negro", "talle": "M"}  # claves normalizadas
    assert [v["estado_stock"] for v in variantes] == ["agotado", "normal"]
    ids = [v["id"] for v in variantes]
    assert (
        _uno(
            engine_directo,
            f"SELECT COUNT(*) FROM movimientos_stock WHERE variante_id IN ({ids[0]},{ids[1]})",
        )
        == 1
    )


def test_sku_duplicado_es_422_y_no_guarda_nada(admin, engine_directo):
    productos_antes = _uno(engine_directo, "SELECT COUNT(*) FROM productos")
    r = admin.post(
        "/api/v1/productos", _producto_simple(nombre="Otro", sku="rem-bas-001")
    )  # mayúsculas distintas
    assert r.status_code == 422
    campos = r.get_json()["error"]["details"]["campos"]
    assert "sku" in campos["variantes"]["0"]

    cuerpo = _producto_simple(nombre="Doble", sku="DUP-1", tiene_variantes=True)
    cuerpo["variantes"] = [
        {**cuerpo["variantes"][0], "atributos": {"talle": "S"}},
        {**cuerpo["variantes"][0], "atributos": {"talle": "M"}, "sku": "dup-1"},
    ]
    r = admin.post("/api/v1/productos", cuerpo)
    assert (
        r.status_code == 422
        and "sku" in r.get_json()["error"]["details"]["campos"]["variantes"]["1"]
    )

    r = admin.post(
        "/api/v1/productos",
        _producto_simple(nombre="Código", sku="NUEVO-9", stock_inicial=0)
        | {"variantes": [{**_producto_simple()["variantes"][0], "codigo_barras": "7790001112223"}]},
    )
    assert r.status_code == 422
    assert _uno(engine_directo, "SELECT COUNT(*) FROM productos") == productos_antes


@pytest.mark.parametrize(
    ("cambio", "campo"),
    [
        ({"precio_venta": "10.999"}, "precio_venta"),
        ({"precio_compra": -1}, "precio_compra"),
        ({"precio_venta": "abc"}, "precio_venta"),
        ({"stock_inicial": -5}, "stock_inicial"),
        ({"stock_inicial": 2.5}, "stock_inicial"),
        ({"sku": "con espacio"}, "sku"),
        ({"stock_actual": 99}, "stock_actual"),  # campo no permitido
    ],
)
def test_validaciones_de_variante(admin, cambio, campo):
    cuerpo = _producto_simple(nombre="Validación")
    cuerpo["variantes"][0].update(cambio)
    r = admin.post("/api/v1/productos", cuerpo)
    assert r.status_code == 422
    assert campo in r.get_json()["error"]["details"]["campos"]["variantes"]["0"]


def test_producto_sin_variantes_admite_solo_una(admin):
    cuerpo = _producto_simple()
    cuerpo["variantes"].append({**cuerpo["variantes"][0], "sku": "OTRO-SKU-77"})
    r = admin.post("/api/v1/productos", cuerpo)
    assert r.status_code == 422 and "variantes" in r.get_json()["error"]["details"]["campos"]


def test_alta_idempotente_no_duplica_stock(admin, engine_directo):
    clave = str(uuid.uuid4())
    cuerpo = _producto_simple(nombre="Hoodie Oversize", sku="HOO-OVS-1", stock_inicial=7)
    r1 = admin.post("/api/v1/productos", cuerpo, clave=clave)
    r2 = admin.post("/api/v1/productos", cuerpo, clave=clave)
    assert r1.status_code == r2.status_code == 201 and r2.headers["Idempotent-Replayed"] == "true"
    assert (
        _uno(engine_directo, "SELECT COUNT(*) FROM productos WHERE nombre='Hoodie Oversize'") == 1
    )
    assert _uno(engine_directo, "SELECT stock_actual FROM variantes WHERE sku='HOO-OVS-1'") == 7


def test_stock_no_se_edita_directamente(admin, engine_directo):
    variante = _uno(engine_directo, "SELECT id FROM variantes WHERE sku='HOO-OVS-1'")
    r = admin.patch(f"/api/v1/variantes/{variante}", {"stock_actual": 500})
    assert r.status_code == 422 and "stock_actual" in r.get_json()["error"]["details"]["campos"]
    r = admin.patch(f"/api/v1/variantes/{variante}", {"precio_venta": "3500.50", "stock_minimo": 2})
    assert r.status_code == 200 and r.get_json()["data"]["stock_actual"] == 7
    antes = _uno(
        engine_directo,
        "SELECT datos_antes FROM auditoria WHERE accion='variante.actualizar' ORDER BY id DESC LIMIT 1",
    )
    assert "2999.90" in antes  # el precio anterior queda auditado


def test_variantes_nuevas_y_reglas(admin, engine_directo):
    simple = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='HOO-OVS-1'")
    r = admin.post(
        f"/api/v1/productos/{simple}/variantes",
        {"sku": "HOO-OVS-2", "atributos": {"talle": "L"}, "precio_compra": 1, "precio_venta": 2},
    )
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "producto_sin_variantes"

    pantalon = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='PAN-NEG-M'")
    r = admin.post(
        f"/api/v1/productos/{pantalon}/variantes",
        {
            "sku": "PAN-NEG-XL",
            "atributos": {"talle": "M", "color": "negro"},
            "precio_compra": 1,
            "precio_venta": 2,
        },
    )
    assert (
        r.status_code == 422 and "atributos" in r.get_json()["error"]["details"]["campos"]
    )  # combinación repetida
    r = admin.post(
        f"/api/v1/productos/{pantalon}/variantes",
        {
            "sku": "PAN-NEG-XL",
            "atributos": {"talle": "XL", "color": "Negro"},
            "precio_compra": 8000,
            "precio_venta": 15000,
            "stock_inicial": 3,
        },
    )
    assert r.status_code == 201 and r.get_json()["data"]["stock_actual"] == 3


# ------------------------------------------------------------------ búsqueda y filtros
def _nombres(nav, query):
    r = nav.get(f"/api/v1/productos?{query}")
    assert r.status_code == 200, r.get_json()
    return [p["nombre"] for p in r.get_json()["data"]]


def test_busqueda_por_nombre_sku_y_codigo(admin):
    assert _nombres(admin, "q=pantal") == ["Pantalón Negro"]
    assert _nombres(admin, "q=REM-BAS") == ["Remera Básica"]  # prefijo de SKU
    assert _nombres(admin, "q=7790001112223") == ["Pantalón Negro"]  # código de barras exacto
    assert _nombres(admin, "q=%25") == []  # "%" literal, no comodín
    assert _nombres(admin, "q=_") == []


def test_filtros_estado_categoria_y_paginacion(admin, engine_directo):
    assert "Pantalón Negro" in _nombres(admin, "estado=agotado")  # tiene una variante en 0
    categoria = _uno(engine_directo, "SELECT id FROM categorias WHERE nombre='Remeras'")
    assert _nombres(admin, f"categoria_id={categoria}") == ["Remera Básica"]

    r = admin.get("/api/v1/productos?por_pagina=1&orden=-stock").get_json()
    assert r["meta"]["por_pagina"] == 1 and r["meta"]["total"] >= 3 and len(r["data"]) == 1
    fila = r["data"][0]
    assert {"stock_total", "cantidad_variantes", "precio_venta_min", "variantes_agotadas"} <= set(
        fila
    )
    assert admin.get("/api/v1/productos?estado=raro").status_code == 422
    assert admin.get("/api/v1/productos?orden=precio_compra").status_code == 422


def test_desactivar_conserva_historial(admin, engine_directo):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='HOO-OVS-1'")
    movimientos = _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock")
    r = admin.patch(f"/api/v1/productos/{producto}", {"activo": False})
    assert r.status_code == 200 and r.get_json()["data"]["activo"] is False

    assert "Hoodie Oversize" not in _nombres(admin, "")  # por defecto solo activos
    assert "Hoodie Oversize" in _nombres(admin, "activo=0")
    assert admin.get(f"/api/v1/productos/{producto}").status_code == 200
    assert _uno(engine_directo, "SELECT COUNT(*) FROM productos WHERE id=:p", p=producto) == 1
    assert _uno(engine_directo, "SELECT COUNT(*) FROM movimientos_stock") == movimientos


def test_categoria_desactivada_no_se_asigna(admin, engine_directo):
    r = admin.post("/api/v1/categorias", {"nombre": "Temporada pasada"})
    categoria = r.get_json()["data"]["id"]
    assert admin.patch(f"/api/v1/categorias/{categoria}", {"activo": False}).status_code == 200
    r = admin.post("/api/v1/productos", _producto_simple(nombre="Viejo", categoria_id=categoria))
    assert r.status_code == 422 and "categoria_id" in r.get_json()["error"]["details"]["campos"]


# ------------------------------------------------------------------ costos ocultos
def test_empleado_no_ve_costos(admin, empleado, engine_directo):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='PAN-NEG-L'")
    variante = _uno(engine_directo, "SELECT id FROM variantes WHERE sku='PAN-NEG-L'")
    for url in (
        "/api/v1/productos",
        f"/api/v1/productos/{producto}",
        f"/api/v1/variantes/{variante}",
    ):
        r = empleado.get(url)
        assert r.status_code == 200
        assert not (_claves_recursivas(r.get_json()) & CLAVES_DE_COSTO), url
    assert (
        "precio_compra"
        in admin.get(f"/api/v1/productos/{producto}").get_json()["data"]["variantes"][0]
    )


@pytest.mark.parametrize(
    ("metodo", "url"),
    [
        ("post", "/api/v1/productos"),
        ("patch", "/api/v1/productos/1"),
        ("patch", "/api/v1/variantes/1"),
        ("post", "/api/v1/productos/1/variantes"),
    ],
)
def test_empleado_no_edita_catalogo(empleado, metodo, url):
    assert getattr(empleado, metodo)(url, {"nombre": "X"}).status_code == 403


# ------------------------------------------------------------------ imágenes
def _carpeta_uploads(app) -> Path:
    return Path(app.instance_path) / "uploads" / "productos"


def test_imagen_valida_se_recodifica_sin_metadatos(app_cat, admin, empleado, engine_directo):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='REM-BAS-001'")
    exif = Image.Exif()
    exif[0x010F] = "CamaraSecreta"  # Make
    jpeg = _imagen("JPEG", (2400, 1200), exif=exif.tobytes())
    assert b"CamaraSecreta" in jpeg  # el original SÍ trae metadatos
    r = admin.subir(
        f"/api/v1/productos/{producto}/imagen", {"imagen": (io.BytesIO(jpeg), "foto.jpg")}
    )
    assert r.status_code == 200, r.get_json()
    url = r.get_json()["data"]["imagen_url"]
    assert url.startswith("/api/v1/archivos/productos/") and url.endswith(".webp")

    # Con sesión (incluso empleado) se ve; sin sesión, no.
    servida = empleado.get(url)
    assert servida.status_code == 200 and servida.mimetype == "image/webp"
    assert "private" in servida.headers["Cache-Control"]
    assert app_cat.test_client().get(url).status_code == 401

    datos = servida.data
    servida.close()  # libera el archivo (en Windows no se puede borrar mientras está abierto)
    with Image.open(io.BytesIO(datos)) as guardada:
        assert guardada.format == "WEBP" and max(guardada.size) == 1600  # redimensionada
        assert b"CamaraSecreta" not in datos and not guardada.getexif()

    # Reemplazar elimina el archivo anterior
    archivos_antes = set(_carpeta_uploads(app_cat).glob("*.webp"))
    r = admin.subir(
        f"/api/v1/productos/{producto}/imagen", {"imagen": (io.BytesIO(_imagen("PNG")), "otra.png")}
    )
    assert r.status_code == 200
    archivos_despues = set(_carpeta_uploads(app_cat).glob("*.webp"))
    assert len(archivos_despues) == len(archivos_antes) and archivos_despues != archivos_antes


@pytest.mark.parametrize(
    ("contenido", "nombre"),
    [
        (b"esto no es una imagen, aunque se llame .png", "falsa.png"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "truncada.png"),  # firma PNG con contenido basura
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "dibujo.svg"),
        (b"GIF89a" + b"\x00" * 100, "anim.gif"),
    ],
)
def test_archivos_que_no_son_imagenes_validas_se_rechazan(
    app_cat, admin, engine_directo, contenido, nombre
):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='PAN-NEG-L'")
    antes = (
        set(_carpeta_uploads(app_cat).glob("*")) if _carpeta_uploads(app_cat).exists() else set()
    )
    r = admin.subir(
        f"/api/v1/productos/{producto}/imagen", {"imagen": (io.BytesIO(contenido), nombre)}
    )
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "imagen_invalida"
    despues = (
        set(_carpeta_uploads(app_cat).glob("*")) if _carpeta_uploads(app_cat).exists() else set()
    )
    assert despues == antes  # no queda ningún archivo


def test_imagen_demasiado_grande(
    url_base_temporal, entorno_limpio, monkeypatch, secret_fuerte, cuentas, engine_directo
):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", secret_fuerte)
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    app = crear_app(url_base_temporal)
    nav = Navegador(app)
    nav.login("admin@example.com", PWD_ADMIN)
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='PAN-NEG-L'")
    grande = b"\x89PNG\r\n\x1a\n" + b"\x00" * (1024 * 1024 + 10)
    r = nav.subir(f"/api/v1/productos/{producto}/imagen", {"imagen": (io.BytesIO(grande), "g.png")})
    assert r.status_code == 413
    with app.app_context():
        db.engine.dispose()


@pytest.mark.parametrize(
    "ruta",
    [
        "/api/v1/archivos/productos/..%2F..%2F.env",
        "/api/v1/archivos/productos/../../.env",
        "/api/v1/archivos/productos/" + "a" * 32 + ".png",
        "/api/v1/archivos/productos/" + "0" * 32 + ".webp",  # formato válido pero inexistente
    ],
)
def test_archivos_no_permite_salir_de_la_carpeta(empleado, ruta):
    assert empleado.get(ruta).status_code == 404


def test_empleado_no_sube_imagenes(empleado, engine_directo):
    producto = _uno(engine_directo, "SELECT producto_id FROM variantes WHERE sku='PAN-NEG-L'")
    r = empleado.subir(
        f"/api/v1/productos/{producto}/imagen", {"imagen": (io.BytesIO(_imagen()), "x.png")}
    )
    assert r.status_code == 403


def test_conciliacion_final(engine_directo):
    with engine_directo.connect() as c:
        assert conciliacion.verificar(c) == {"saldos_descuadrados": [], "cadena_rota": []}

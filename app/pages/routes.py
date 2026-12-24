"""Páginas del panel. El HTML es solo el armazón: los datos llegan por la API, que es la
que aplica permisos. El menú muestra a cada rol solo lo que puede usar."""

from __future__ import annotations

import re

from flask import Response, g, redirect, render_template, request, url_for
from flask_login import current_user

from app.errors import PermisoDenegadoError
from app.extensions import db
from app.models import Configuracion
from app.pages import bp
from app.security.permisos import puede
from app.services import politicas
from app.services.negocio import presentar

# Grupo -> (endpoint, texto, icono, permisos: alcanza con uno; vacío = cualquier sesión).
# Un grupo sin ninguna opción permitida para el rol no se muestra.
MENU = {
    "": (("pages.inicio", "Inicio", "inicio", ("productos.ver",)),),
    "Vender": (
        ("pages.ventas", "Ventas", "ventas", ("ventas.ver", "ventas.registrar")),
        ("pages.pedidos", "Pedidos", "pedidos", ("pedidos.ver",)),
        ("pages.clientes", "Clientes", "clientes", ("clientes.ver",)),
        ("pages.listas", "Listas de precios", "listas", ("precios.editar",)),
    ),
    "Stock": (
        ("pages.productos", "Productos", "productos", ("productos.ver",)),
        ("pages.categorias", "Categorías", "categorias", ("categorias.editar",)),
        ("pages.compras", "Compras", "compras", ("compras.ver", "compras.registrar")),
        ("pages.proveedores", "Proveedores", "proveedores", ("proveedores.ver",)),
        (
            "pages.movimientos",
            "Movimientos",
            "movimientos",
            ("movimientos.ver", "compras.registrar", "stock.ajustar"),
        ),
        ("pages.conteo", "Conteo físico", "conteo", ("stock.ajustar",)),
        ("pages.importacion", "Importación", "importacion", ("importacion.ejecutar",)),
    ),
    "Resultados": (
        ("pages.informes", "Informes", "informes", ("informes.ver",)),
        ("pages.analisis", "Análisis", "analisis", ("informes.ver",)),
    ),
    "Administración": (
        ("pages.usuarios", "Usuarios", "usuarios", ("usuarios.administrar",)),
        ("pages.auditoria", "Auditoría", "auditoria", ("auditoria.ver",)),
        ("pages.configuracion", "Configuración", "configuracion", ("configuracion.administrar",)),
    ),
    "Cuenta": (("pages.cuenta", "Mi cuenta", "cuenta", ()),),
}


# Barra inferior del celular: los primeros cuatro que el rol pueda usar. El resto queda en "Más".
ACCESOS_CELULAR = (
    "pages.inicio",
    "pages.ventas",
    "pages.productos",
    "pages.pedidos",
    "pages.compras",
    "pages.clientes",
    "pages.movimientos",
)


def _permitido(permisos: tuple[str, ...]) -> bool:
    return not permisos or any(puede(p) for p in permisos)


_RUTA_INTERNA = re.compile(r"/(?!/)[^\\\x00-\x20\x7f]*")


def _destino_seguro(valor: str | None) -> str:
    """Solo rutas internas ("/algo"); evita redirecciones abiertas a otros sitios.

    Los navegadores descartan tabulaciones y saltos de línea: "/<tab>/sitio" es "//sitio".
    """
    if valor and _RUTA_INTERNA.fullmatch(valor):
        return valor
    return url_for("pages.inicio")


def _configuracion(clave: str) -> dict:
    registro = db.session.get(Configuracion, clave)
    return (registro.valor or {}) if registro else {}


def _menu(actual: str) -> list[dict]:
    """Grupos del menú con las opciones que el usuario puede usar."""
    grupos = [
        {
            "titulo": titulo,
            "opciones": [
                {
                    "endpoint": endpoint,
                    "url": url_for(endpoint),
                    "texto": texto,
                    "icono": icono,
                    "activo": endpoint == actual,
                }
                for endpoint, texto, icono, permisos in entradas
                if _permitido(permisos)
            ],
        }
        for titulo, entradas in MENU.items()
    ]
    return [g for g in grupos if g["opciones"]]


def _pagina(plantilla: str, endpoint: str, **datos):
    _, titulo, _, permisos = next(
        e for entradas in MENU.values() for e in entradas if e[0] == endpoint
    )
    if not _permitido(permisos):
        raise PermisoDenegadoError()
    menu = _menu(endpoint)
    opciones = {o["endpoint"]: o for grupo in menu for o in grupo["opciones"]}
    return render_template(
        plantilla,
        menu=menu,
        accesos=[opciones[a] for a in ACCESOS_CELULAR if a in opciones][:4],
        usuario=current_user,
        moneda=_configuracion("moneda").get("codigo") or "ARS",
        negocio=presentar(_configuracion("negocio")),
        titulo=titulo,
        **datos,
    )


def _ayuda_descuento() -> str | None:
    """Límite de descuento de quien vende; None si no tiene."""
    return None if puede("precios.editar") else politicas.ayuda_descuento(db.session)


@bp.get("/robots.txt")
def robots():
    return Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")


@bp.get("/login")
def login():
    if g.get("usuario_id") is not None:
        return redirect(_destino_seguro(request.args.get("siguiente")))
    return render_template("login.html", siguiente=_destino_seguro(request.args.get("siguiente")))


@bp.get("/")
def inicio():
    return _pagina("paginas/inicio.html", "pages.inicio")


@bp.get("/productos")
def productos():
    return _pagina("paginas/productos.html", "pages.productos")


@bp.get("/ventas")
def ventas():
    return _pagina("paginas/ventas.html", "pages.ventas", ayuda_descuento=_ayuda_descuento())


@bp.get("/movimientos")
def movimientos():
    return _pagina("paginas/movimientos.html", "pages.movimientos")


@bp.get("/conteo")
def conteo():
    return _pagina("paginas/conteo.html", "pages.conteo")


@bp.get("/informes")
def informes():
    return _pagina("paginas/informes.html", "pages.informes")


@bp.get("/auditoria")
def auditoria():
    return _pagina("paginas/auditoria.html", "pages.auditoria")


@bp.get("/configuracion")
def configuracion():
    return _pagina("paginas/configuracion.html", "pages.configuracion")


@bp.get("/compras")
def compras():
    return _pagina("paginas/compras.html", "pages.compras")


@bp.get("/proveedores")
def proveedores():
    return _pagina("paginas/proveedores.html", "pages.proveedores")


@bp.get("/categorias")
def categorias():
    return _pagina("paginas/categorias.html", "pages.categorias")


@bp.get("/importacion")
def importacion():
    return _pagina("paginas/importacion.html", "pages.importacion")


@bp.get("/usuarios")
def usuarios():
    return _pagina("paginas/usuarios.html", "pages.usuarios")


@bp.get("/cuenta")
def cuenta():
    return _pagina("paginas/cuenta.html", "pages.cuenta")


@bp.get("/clientes")
def clientes():
    return _pagina("paginas/clientes.html", "pages.clientes")


@bp.get("/pedidos")
def pedidos():
    return _pagina("paginas/pedidos.html", "pages.pedidos", ayuda_descuento=_ayuda_descuento())


@bp.get("/listas-precios")
def listas():
    return _pagina("paginas/listas.html", "pages.listas")


@bp.get("/analisis")
def analisis():
    return _pagina("paginas/analisis.html", "pages.analisis")

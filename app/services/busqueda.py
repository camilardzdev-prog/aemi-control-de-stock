"""Búsqueda rápida de productos y variantes, apoyada en índices.

Un texto se busca por tres caminos, cada uno con su índice:

1. **Código de barras exacto** (``uq_variantes_codigo_barras``): lo que manda un lector.
2. **SKU por prefijo** (``uq_variantes_sku``): ``LIKE 'texto%'`` recorre solo un rango.
3. **Palabras del nombre o la descripción** (``ft_productos_nombre_descripcion``, FULLTEXT
   en modo booleano): cada palabra se busca como prefijo (``+remer*`` encuentra "Remera")
   y todas deben aparecer, en cualquier orden.

Nunca se usa ``LIKE '%texto%'``: obliga a leer la tabla completa y con miles de productos
se nota en cada tecla.

Límites del índice FULLTEXT de InnoDB (configuración por defecto del servidor):

- No indexa palabras de menos de ``innodb_ft_min_token_size`` letras (3) ni las palabras
  vacías de su lista ("the", "with", "for"...). Esas palabras se descartan del criterio:
  si se exigieran, ningún producto coincidiría ("remera de algodón" no encontraría nada
  por el "de").
- Si el texto no deja ninguna palabra útil (por ejemplo "ab"), el nombre se busca por
  prefijo con ``ix_productos_nombre``.
"""

from __future__ import annotations

import re

from sqlalchemy import and_, func, literal_column, select, union_all
from sqlalchemy.dialects.mysql import match
from sqlalchemy.orm import Session

from app.models import Presentacion, Producto, Variante
from app.services import imagenes
from app.services.catalogo import serializar_variante
from app.services.filtros import patron_like

LONGITUD_MAXIMA = 100
LIMITE_DEFECTO = 20
LIMITE_MAXIMO = 50
LARGO_MINIMO_PALABRA = 3  # innodb_ft_min_token_size por defecto

# Lista de palabras vacías por defecto de InnoDB (INFORMATION_SCHEMA.INNODB_FT_DEFAULT_STOPWORD)
# con 3 letras o más: no están en el índice, así que exigirlas no encontraría nada.
PALABRAS_VACIAS = frozenset(
    {
        "about", "are", "com", "for", "from", "how", "that", "the", "this", "was",
        "what", "when", "where", "who", "will", "with", "und", "www",
    }
)  # fmt: skip

_PALABRA = re.compile(r"\w+", re.UNICODE)

# Prioridad con la que se ordenan los resultados: lo exacto primero.
POR_CODIGO, POR_SKU, POR_NOMBRE = 3, 2, 1


def criterio_fulltext(texto: str) -> str | None:
    """Arma el criterio booleano: ``+palabra*`` por cada palabra indexable.

    Solo se toman letras, números y guion bajo, así que los operadores de FULLTEXT
    (``+ - < > ( ) ~ * " @``) que escriba el usuario nunca llegan a la consulta.
    """
    palabras = []
    for palabra in _PALABRA.findall(texto.lower()):
        indexable = len(palabra) >= LARGO_MINIMO_PALABRA and palabra not in PALABRAS_VACIAS
        if indexable and palabra not in palabras:
            palabras.append(palabra)
    return " ".join(f"+{p}*" for p in palabras) or None


def _condicion_nombre(texto: str):
    """Condición sobre ``productos`` (con índice) y su relevancia (None si no hay FULLTEXT)."""
    criterio = criterio_fulltext(texto)
    if criterio:
        # Mismas columnas que el índice FULLTEXT: si no, MySQL no puede usarlo.
        coincide = match(Producto.nombre, Producto.descripcion, against=criterio).in_boolean_mode()
        return coincide, coincide
    return Producto.nombre.like(patron_like(texto, prefijo=True), escape="\\"), None


def _admite_codigo(texto: str) -> bool:
    return 0 < len(texto) <= 64 and not any(c.isspace() for c in texto)


# ------------------------------------------------------------------ productos
def ids_productos(texto: str):
    """Subconsulta con los id de productos que coinciden por nombre, SKU o código.

    El listado la usa como tabla derivada (``JOIN``): MySQL la materializa una sola vez
    y arranca por esos pocos productos en lugar de recorrer el catálogo.
    """
    condicion, _ = _condicion_nombre(texto)
    ramas = [select(Producto.id.label("id")).where(condicion)]
    if _admite_codigo(texto):
        ramas.append(
            select(Variante.producto_id).where(
                Variante.sku.like(patron_like(texto, prefijo=True), escape="\\")
            )
        )
        ramas.append(select(Variante.producto_id).where(Variante.codigo_barras == texto))
    return union_all(*ramas)


# ------------------------------------------------------------------ variantes
def _rama(condicion, prioridad: int, orden, *, filtros, limite: int, relevancia=None):
    """Un camino de búsqueda. Se limita por separado: no lee más filas de las que se muestran."""
    if relevancia is None:
        relevancia = literal_column("0")
    return (
        select(
            Variante.id.label("id"),
            literal_column(str(prioridad)).label("prioridad"),
            relevancia.label("relevancia"),
        )
        .join(Producto, Producto.id == Variante.producto_id)
        .where(condicion, *filtros)
        .order_by(*orden)
        .limit(limite)
        .subquery()
    )


def _candidatos(texto: str, *, con_stock: bool, limite: int):
    """Subconsulta con cada variante que coincide y la mejor razón por la que coincidió."""
    filtros = [Variante.activo.is_(True), Producto.activo.is_(True)]
    if con_stock:
        filtros.append(Variante.stock_actual > 0)
    comun = {"filtros": filtros, "limite": limite}

    por_nombre, relevancia = _condicion_nombre(texto)
    orden = [Producto.nombre, Variante.sku]
    if relevancia is not None:
        orden.insert(0, relevancia.desc())
    ramas = [_rama(por_nombre, POR_NOMBRE, orden, relevancia=relevancia, **comun)]
    if _admite_codigo(texto):
        por_sku = Variante.sku.like(patron_like(texto, prefijo=True), escape="\\")
        por_bulto = Variante.id.in_(
            select(Presentacion.variante_id).where(
                Presentacion.codigo_barras == texto, Presentacion.activo.is_(True)
            )
        )
        ramas += [
            _rama(por_sku, POR_SKU, [Variante.sku], **comun),
            _rama(Variante.codigo_barras == texto, POR_CODIGO, [Variante.id], **comun),
            _rama(por_bulto, POR_CODIGO, [Variante.id], **comun),
        ]

    todas = union_all(*(select(r.c.id, r.c.prioridad, r.c.relevancia) for r in ramas)).subquery()
    return (
        select(
            todas.c.id,
            func.max(todas.c.prioridad).label("prioridad"),
            func.max(todas.c.relevancia).label("relevancia"),
        )
        .group_by(todas.c.id)
        .subquery()
    )


def _bulto_escaneado(consulta, texto: str):
    """Si el texto es el código de un bulto, agrega esa presentación a la misma consulta."""
    if not _admite_codigo(texto):
        return consulta.add_columns(*(literal_column("NULL") for _ in range(3)))
    return consulta.add_columns(
        Presentacion.id, Presentacion.nombre, Presentacion.factor
    ).outerjoin(
        Presentacion,
        and_(
            Presentacion.variante_id == Variante.id,
            Presentacion.codigo_barras == texto,
            Presentacion.activo.is_(True),
        ),
    )


def buscar_variantes(
    session: Session,
    texto: str,
    *,
    con_stock: bool = False,
    limite: int = LIMITE_DEFECTO,
    ver_costos: bool = False,
) -> list[dict]:
    """Variantes activas de productos activos que coinciden con el texto, en UNA consulta.

    Orden: código de barras exacto, después SKU por prefijo, después nombre por relevancia.
    """
    texto = texto.strip()[:LONGITUD_MAXIMA]
    if not texto:
        return []
    limite = max(1, min(int(limite), LIMITE_MAXIMO))

    mejores = _candidatos(texto, con_stock=con_stock, limite=limite)
    consulta = (
        select(Variante, Producto.nombre, Producto.imagen_path)
        .join(mejores, mejores.c.id == Variante.id)
        .join(Producto, Producto.id == Variante.producto_id)
    )
    filas = session.execute(
        _bulto_escaneado(consulta, texto)
        .order_by(
            mejores.c.prioridad.desc(),
            mejores.c.relevancia.desc(),
            Producto.nombre,
            Variante.sku,
        )
        .limit(limite)
    ).all()
    return [
        {
            **serializar_variante(variante, ver_costos=ver_costos),
            "producto": {
                "id": variante.producto_id,
                "nombre": nombre,
                "imagen_url": imagenes.url_publica(imagen),
            },
            "presentacion_escaneada": (
                {"id": bulto_id, "nombre": bulto, "factor": factor} if bulto_id else None
            ),
        }
        for variante, nombre, imagen, bulto_id, bulto, factor in filas
    ]

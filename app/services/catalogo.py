"""Catálogo: categorías, productos y variantes.

Reglas:
- Nada se borra: productos, variantes y categorías se desactivan (el historial queda).
- SKU y código de barras únicos en todo el sistema (sin distinguir mayúsculas):
  un duplicado se informa como error de validación (422) en el campo correspondiente.
- El stock inicial se registra como movimiento ``stock_inicial`` (services/stock.py).
- Los costos (precio de compra y márgenes) solo se serializan con ``ver_costos=True``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, Row, Select, and_, case, func, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import Categoria, Producto, Variante
from app.services import auditoria, imagenes, stock
from app.services.filtros import patron_like

# ------------------------------------------------------------------ utilidades


def _normalizar_atributos(atributos: dict | None) -> dict | None:
    if not atributos:
        return None
    return {k.strip().lower(): v.strip() for k, v in sorted(atributos.items())}


def _clave_atributos(atributos: dict | None) -> tuple:
    return tuple(sorted((k, v.lower()) for k, v in (atributos or {}).items()))


def estado_stock(variante: Variante) -> str:
    if variante.stock_actual == 0:
        return "agotado"
    if variante.stock_actual <= variante.stock_minimo:
        return "bajo"
    return "normal"


# ------------------------------------------------------------------ serialización
def serializar_categoria(categoria: Categoria, productos_activos: int | None = None) -> dict:
    datos = {
        "id": categoria.id,
        "nombre": categoria.nombre,
        "descripcion": categoria.descripcion,
        "activo": bool(categoria.activo),
    }
    if productos_activos is not None:
        datos["productos_activos"] = int(productos_activos)
    return datos


def serializar_variante(variante: Variante, *, ver_costos: bool) -> dict:
    datos = {
        "id": variante.id,
        "producto_id": variante.producto_id,
        "sku": variante.sku,
        "codigo_barras": variante.codigo_barras,
        "atributos": variante.atributos or {},
        "precio_venta": variante.precio_venta,
        "stock_actual": variante.stock_actual,
        "stock_minimo": variante.stock_minimo,
        "estado_stock": estado_stock(variante),
        "activo": bool(variante.activo),
    }
    if ver_costos:
        margen = variante.precio_venta - variante.precio_compra
        datos["precio_compra"] = variante.precio_compra
        datos["margen"] = margen
        datos["margen_porcentaje"] = precision.porcentaje(margen, variante.precio_venta)
    return datos


def serializar_producto(session: Session, producto: Producto, *, ver_costos: bool) -> dict:
    variantes = session.scalars(
        select(Variante).where(Variante.producto_id == producto.id).order_by(Variante.id)
    ).all()
    categoria = session.get(Categoria, producto.categoria_id) if producto.categoria_id else None
    return {
        "id": producto.id,
        "nombre": producto.nombre,
        "descripcion": producto.descripcion,
        "categoria": {"id": categoria.id, "nombre": categoria.nombre} if categoria else None,
        "imagen_url": imagenes.url_publica(producto.imagen_path),
        "tiene_variantes": bool(producto.tiene_variantes),
        "activo": bool(producto.activo),
        "stock_total": sum(v.stock_actual for v in variantes if v.activo),
        "variantes": [serializar_variante(v, ver_costos=ver_costos) for v in variantes],
        "creado_en": producto.creado_en,
        "actualizado_en": producto.actualizado_en,
    }


# ------------------------------------------------------------------ categorías
def _nombre_categoria_libre(session: Session, nombre: str, excluir_id: int | None = None) -> None:
    consulta = select(Categoria.id).where(Categoria.nombre == nombre)  # collation sin mayúsculas
    if excluir_id is not None:
        consulta = consulta.where(Categoria.id != excluir_id)
    if session.scalar(consulta) is not None:
        raise ValidacionError(
            details={"campos": {"nombre": ["Ya existe una categoría con ese nombre."]}}
        )


def crear_categoria(session: Session, datos: dict, *, actor_id: int) -> Categoria:
    _nombre_categoria_libre(session, datos["nombre"])
    categoria = Categoria(nombre=datos["nombre"], descripcion=datos.get("descripcion") or None)
    session.add(categoria)
    session.flush()
    session.refresh(categoria)
    auditoria.registrar(
        session,
        "categoria.crear",
        "categoria",
        categoria.id,
        despues=serializar_categoria(categoria),
        usuario_id=actor_id,
    )
    return categoria


def actualizar_categoria(
    session: Session, categoria_id: int, cambios: dict, *, actor_id: int
) -> Categoria:
    categoria = session.get(Categoria, categoria_id, with_for_update=True, populate_existing=True)
    if categoria is None:
        raise NoEncontradoError("La categoría no existe.")
    antes = serializar_categoria(categoria)
    if "nombre" in cambios:
        _nombre_categoria_libre(session, cambios["nombre"], excluir_id=categoria.id)
        categoria.nombre = cambios["nombre"]
    if "descripcion" in cambios:
        categoria.descripcion = cambios["descripcion"] or None
    if "activo" in cambios:
        categoria.activo = cambios["activo"]
    session.flush()
    session.refresh(categoria)
    auditoria.registrar(
        session,
        "categoria.actualizar",
        "categoria",
        categoria.id,
        antes=antes,
        despues=serializar_categoria(categoria),
        usuario_id=actor_id,
    )
    return categoria


ORDEN_CATEGORIAS = {"nombre": Categoria.nombre}


def _consulta_categorias() -> Select[Any]:
    """Categorías con la cantidad de productos activos de cada una."""
    conteo = (
        select(Producto.categoria_id, func.count().label("productos_activos"))
        .where(Producto.activo.is_(True))
        .group_by(Producto.categoria_id)
        .subquery()
    )
    return select(Categoria, func.coalesce(conteo.c.productos_activos, 0)).outerjoin(
        conteo, conteo.c.categoria_id == Categoria.id
    )


def categorias(texto: str, activo: bool | None, *, orden: list[ColumnElement[Any]]) -> Select[Any]:
    consulta = _consulta_categorias()
    if texto:
        consulta = consulta.where(Categoria.nombre.like(patron_like(texto), escape="\\"))
    if activo is not None:
        consulta = consulta.where(Categoria.activo.is_(activo))
    return consulta.order_by(*orden, Categoria.id)


def categoria_por_id(session: Session, categoria_id: int) -> Row[Any] | None:
    return session.execute(_consulta_categorias().where(Categoria.id == categoria_id)).first()


def _categoria_asignable(session: Session, categoria_id: int | None) -> None:
    if categoria_id is None:
        return
    categoria = session.get(Categoria, categoria_id)
    if categoria is None or not categoria.activo:
        raise ValidacionError(
            details={"campos": {"categoria_id": ["La categoría no existe o está desactivada."]}}
        )


# ------------------------------------------------------------------ variantes
def _errores_unicidad(
    session: Session, sku: str | None, codigo: str | None, excluir_id=None
) -> dict:
    errores: dict[str, list[str]] = {}
    for campo, valor in (("sku", sku), ("codigo_barras", codigo)):
        if not valor:
            continue
        consulta = select(Variante.id).where(getattr(Variante, campo) == valor)
        if excluir_id is not None:
            consulta = consulta.where(Variante.id != excluir_id)
        if session.scalar(consulta) is not None:
            etiqueta = "SKU" if campo == "sku" else "código de barras"
            errores[campo] = [f"Ya existe una variante con ese {etiqueta}."]
    # El código de un bulto (presentación) tampoco puede repetirse en una variante: el lector
    # de códigos tiene que identificar una sola cosa.
    if codigo and "codigo_barras" not in errores:
        from app.models import Presentacion

        if session.scalar(select(Presentacion.id).where(Presentacion.codigo_barras == codigo)):
            errores["codigo_barras"] = ["Ese código de barras ya lo usa una presentación (bulto)."]
    return errores


def _crear_variante(
    session: Session,
    producto: Producto,
    datos: dict,
    *,
    actor_id: int,
    origen: tuple[str, int] | None = None,
) -> Variante:
    variante = Variante(
        producto_id=producto.id,
        sku=datos["sku"],
        codigo_barras=datos.get("codigo_barras") or None,
        atributos=_normalizar_atributos(datos.get("atributos")),
        precio_compra=datos["precio_compra"],
        precio_venta=datos["precio_venta"],
        stock_minimo=datos.get("stock_minimo", 0),
    )  # stock_actual NO se asigna: nace en 0 (lo exige un trigger)
    session.add(variante)
    session.flush()
    if datos.get("stock_inicial", 0) > 0:
        stock.registrar_movimiento(
            session,
            variante_id=variante.id,
            tipo="stock_inicial",
            cantidad=datos["stock_inicial"],
            motivo=(
                f"Stock inicial (importación #{origen[1]})"
                if origen
                else "Stock inicial al dar de alta la variante"
            ),
            usuario_id=actor_id,
            clave_idempotencia=f"stock_inicial:{variante.id}",
            referencia_tipo=origen[0] if origen else None,
            referencia_id=origen[1] if origen else None,
        )
    session.refresh(variante)
    return variante


# ------------------------------------------------------------------ productos
def crear_producto(
    session: Session, datos: dict, *, actor_id: int, origen: tuple[str, int] | None = None
) -> Producto:
    _categoria_asignable(session, datos.get("categoria_id"))
    errores = {
        i: e
        for i, v in enumerate(datos["variantes"])
        if (e := _errores_unicidad(session, v["sku"], v.get("codigo_barras")))
    }
    if errores:
        raise ValidacionError(details={"campos": {"variantes": errores}})

    producto = Producto(
        nombre=datos["nombre"],
        descripcion=datos.get("descripcion") or None,
        categoria_id=datos.get("categoria_id"),
        tiene_variantes=datos.get("tiene_variantes", False),
    )
    session.add(producto)
    session.flush()
    for v in datos["variantes"]:
        _crear_variante(session, producto, v, actor_id=actor_id, origen=origen)
    session.refresh(producto)
    auditoria.registrar(
        session,
        "producto.crear",
        "producto",
        producto.id,
        despues=serializar_producto(session, producto, ver_costos=True),
        usuario_id=actor_id,
    )
    return producto


def _bloquear_producto(session: Session, producto_id: int) -> Producto:
    producto = session.get(Producto, producto_id, with_for_update=True, populate_existing=True)
    if producto is None:
        raise NoEncontradoError("El producto no existe.")
    return producto


def actualizar_producto(
    session: Session, producto_id: int, cambios: dict, *, actor_id: int
) -> Producto:
    producto = _bloquear_producto(session, producto_id)
    antes = serializar_producto(session, producto, ver_costos=True)
    if "categoria_id" in cambios and cambios["categoria_id"] != producto.categoria_id:
        _categoria_asignable(session, cambios["categoria_id"])
        producto.categoria_id = cambios["categoria_id"]
    for campo in ("nombre", "descripcion", "activo"):
        if campo in cambios:
            setattr(
                producto,
                campo,
                cambios[campo] if campo != "descripcion" else (cambios[campo] or None),
            )
    if cambios.get("tiene_variantes"):
        producto.tiene_variantes = True
    session.flush()
    session.refresh(producto)
    auditoria.registrar(
        session,
        "producto.actualizar",
        "producto",
        producto.id,
        antes=antes,
        despues=serializar_producto(session, producto, ver_costos=True),
        usuario_id=actor_id,
    )
    return producto


def agregar_variante(session: Session, producto_id: int, datos: dict, *, actor_id: int) -> Variante:
    producto = _bloquear_producto(session, producto_id)
    if not producto.tiene_variantes:
        raise ConflictoError(
            "Este producto no maneja variantes. Activá 'tiene_variantes' antes de agregar una.",
            code="producto_sin_variantes",
        )
    if not datos.get("atributos"):
        raise ValidacionError(
            details={"campos": {"atributos": ["Obligatorio en productos con variantes."]}}
        )
    errores = _errores_unicidad(session, datos["sku"], datos.get("codigo_barras"))
    clave = _clave_atributos(_normalizar_atributos(datos["atributos"]))
    existentes = session.scalars(select(Variante).where(Variante.producto_id == producto.id)).all()
    if any(_clave_atributos(v.atributos) == clave for v in existentes):
        errores["atributos"] = ["Ya existe una variante con esos atributos."]
    if errores:
        raise ValidacionError(details={"campos": errores})
    variante = _crear_variante(session, producto, datos, actor_id=actor_id)
    auditoria.registrar(
        session,
        "variante.crear",
        "variante",
        variante.id,
        despues=serializar_variante(variante, ver_costos=True),
        usuario_id=actor_id,
    )
    return variante


def actualizar_variante(
    session: Session, variante_id: int, cambios: dict, *, actor_id: int
) -> Variante:
    variante = stock.bloquear_variante(session, variante_id)
    antes = serializar_variante(variante, ver_costos=True)
    errores = _errores_unicidad(
        session, cambios.get("sku"), cambios.get("codigo_barras"), excluir_id=variante.id
    )
    if "atributos" in cambios:
        normalizados = _normalizar_atributos(cambios["atributos"])
        producto = session.get(Producto, variante.producto_id)
        if producto.tiene_variantes and not normalizados:
            errores["atributos"] = ["Obligatorio en productos con variantes."]
        hermanas = session.scalars(
            select(Variante).where(
                Variante.producto_id == variante.producto_id, Variante.id != variante.id
            )
        ).all()
        if normalizados and any(
            _clave_atributos(h.atributos) == _clave_atributos(normalizados) for h in hermanas
        ):
            errores["atributos"] = ["Ya existe una variante con esos atributos."]
        cambios = {**cambios, "atributos": normalizados}
    if errores:
        raise ValidacionError(details={"campos": errores})
    for campo in (
        "sku",
        "codigo_barras",
        "atributos",
        "precio_compra",
        "precio_venta",
        "stock_minimo",
        "activo",
    ):
        if campo in cambios:
            setattr(
                variante,
                campo,
                cambios[campo] if campo != "codigo_barras" else (cambios[campo] or None),
            )
    session.flush()
    session.refresh(variante)
    auditoria.registrar(
        session,
        "variante.actualizar",
        "variante",
        variante.id,
        antes=antes,
        despues=serializar_variante(variante, ver_costos=True),
        usuario_id=actor_id,
    )
    return variante


def asignar_imagen(
    session: Session, producto_id: int, relativo: str | None, *, actor_id: int
) -> str | None:
    """Asigna (o quita, con None) la imagen. Devuelve la ruta anterior para borrarla."""
    producto = _bloquear_producto(session, producto_id)
    anterior = producto.imagen_path
    producto.imagen_path = relativo
    auditoria.registrar(
        session,
        "producto.imagen",
        "producto",
        producto.id,
        antes={"imagen": anterior},
        despues={"imagen": relativo},
        usuario_id=actor_id,
    )
    return anterior


# ------------------------------------------------------------------ listados
def consulta_productos(
    *,
    texto: str = "",
    categoria_id: int | None = None,
    activo: str = "1",
    estado: str | None = None,
):
    """Consulta del listado con agregados de variantes activas (sin costos).

    Con texto, primero se obtienen los productos que coinciden (nombre por FULLTEXT, SKU
    por prefijo y código exacto, cada uno con su índice: services/busqueda.py) y los
    agregados se calculan solo sobre ellos, no sobre todo el catálogo.
    """
    coincidentes = None
    if texto:
        from app.services.busqueda import ids_productos  # diferido: busqueda usa este módulo

        candidatos = ids_productos(texto).subquery()
        coincidentes = select(candidatos.c.id).distinct().subquery()

    agregados = (
        select(
            Variante.producto_id.label("producto_id"),
            func.count().label("cantidad_variantes"),
            func.coalesce(func.sum(Variante.stock_actual), 0).label("stock_total"),
            func.min(Variante.precio_venta).label("precio_min"),
            func.max(Variante.precio_venta).label("precio_max"),
            func.sum(case((Variante.stock_actual == 0, 1), else_=0)).label("agotadas"),
            func.sum(
                case(
                    (
                        and_(
                            Variante.stock_actual > 0,
                            Variante.stock_actual <= Variante.stock_minimo,
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("bajas"),
        )
        .where(Variante.activo.is_(True))
        .group_by(Variante.producto_id)
    )
    if coincidentes is not None:
        agregados = agregados.join(coincidentes, coincidentes.c.id == Variante.producto_id)
    agregados = agregados.subquery()
    consulta = (
        select(
            Producto,
            Categoria.nombre.label("categoria_nombre"),
            func.coalesce(agregados.c.cantidad_variantes, 0).label("cantidad_variantes"),
            func.coalesce(agregados.c.stock_total, 0).label("stock_total"),
            agregados.c.precio_min,
            agregados.c.precio_max,
            func.coalesce(agregados.c.agotadas, 0).label("agotadas"),
            func.coalesce(agregados.c.bajas, 0).label("bajas"),
        )
        .outerjoin(agregados, agregados.c.producto_id == Producto.id)
        .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
    )
    if coincidentes is not None:
        consulta = consulta.join(coincidentes, coincidentes.c.id == Producto.id)
    if categoria_id is not None:
        consulta = consulta.where(Producto.categoria_id == categoria_id)
    if activo in ("0", "1"):
        consulta = consulta.where(Producto.activo.is_(activo == "1"))
    if estado == "agotado":
        consulta = consulta.where(agregados.c.agotadas > 0)
    elif estado == "bajo":
        consulta = consulta.where(agregados.c.bajas > 0)
    return consulta, agregados


def serializar_fila_listado(fila) -> dict:
    producto = fila[0]
    return {
        "id": producto.id,
        "nombre": producto.nombre,
        "categoria": (
            {"id": producto.categoria_id, "nombre": fila.categoria_nombre}
            if producto.categoria_id
            else None
        ),
        "imagen_url": imagenes.url_publica(producto.imagen_path),
        "tiene_variantes": bool(producto.tiene_variantes),
        "activo": bool(producto.activo),
        "cantidad_variantes": int(fila.cantidad_variantes),
        "stock_total": int(fila.stock_total),
        "precio_venta_min": fila.precio_min,
        "precio_venta_max": fila.precio_max,
        "variantes_agotadas": int(fila.agotadas),
        "variantes_stock_bajo": int(fila.bajas),
    }

"""Precios mayoristas: listas con escalas por cantidad, presentaciones (bultos) y cotización.

Única fuente de verdad del precio de venta (ventas, pedidos y la vista previa del carrito
usan ``cotizar``). El navegador nunca envía precios: solo variante y cantidad.

Reglas:
- Cantidades SIEMPRE en unidades base enteras. Un ítem puede venir como ``cantidad`` o
  como ``presentacion_id`` + ``cantidad_presentacion``; se convierte con el factor entero
  de la presentación (``cantidad = cantidad_presentacion * factor``): sin redondeos.
- Precio unitario: en la lista aplicable, la escala de mayor ``cantidad_minima`` que no
  supere la cantidad del ítem; si no hay ninguna, el precio base de la variante.
- Lista aplicable: la que se elige a mano (requiere ``precios.editar``) o la del cliente.
- Importes con ``app.precision`` (Decimal exacto, ROUND_HALF_UP solo si hiciera falta).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import (
    ConflictoError,
    NoEncontradoError,
    PermisoDenegadoError,
    ValidacionError,
)
from app.models import ListaPrecios, PrecioLista, Presentacion, Producto, Variante
from app.models.mayorista import FACTOR_MAXIMO
from app.schemas.catalogo import MAX_STOCK
from app.services import auditoria

CERO = Decimal("0.00")


@dataclass
class Linea:
    indice: int
    variante: Variante
    presentacion: Presentacion | None
    cantidad_presentacion: int | None
    cantidad: int  # unidades base
    precio_unitario: Decimal = CERO
    subtotal: Decimal = CERO
    origen: str = "base"  # "base" | "lista" | "pedido"
    escala_desde: int | None = None

    @property
    def factor(self) -> int | None:
        return self.presentacion.factor if self.presentacion else None

    def a_dict(self) -> dict:
        return {
            "variante_id": self.variante.id,
            "sku": self.variante.sku,
            "presentacion": (
                {
                    "id": self.presentacion.id,
                    "nombre": self.presentacion.nombre,
                    "factor": self.factor,
                }
                if self.presentacion
                else None
            ),
            "cantidad_presentacion": self.cantidad_presentacion,
            "cantidad": self.cantidad,
            "precio_unitario": self.precio_unitario,
            "subtotal": self.subtotal,
            "origen_precio": self.origen,
            "escala_desde": self.escala_desde,
        }


# ------------------------------------------------------------------ ítems y presentaciones
def variantes_de(session: Session, items: Sequence[Mapping[str, Any]]) -> dict[int, Variante]:
    """Variantes de los ítems, sin bloquearlas: para cotizar."""
    ids = {i["variante_id"] for i in items}
    return {v.id: v for v in session.scalars(select(Variante).where(Variante.id.in_(ids)))}


def lineas_desde_items(
    session: Session,
    items: Sequence[Mapping[str, Any]],
    variantes: dict[int, Variante],
    *,
    exigir_producto_activo: bool = True,
    permitir_inactivos: bool = False,
) -> list[Linea]:
    """Valida variantes y presentaciones, y convierte todo a unidades base.

    Para vender, la variante y su producto deben estar activos; para comprar alcanza con
    la variante (``exigir_producto_activo=False``), como antes de la migración 0003.
    ``permitir_inactivos`` lo usa solo la entrega de un pedido ya reservado: desactivar un
    producto impide compromisos nuevos, no cumplir los que ya se tomaron.
    """
    ids_presentacion = {i["presentacion_id"] for i in items if i.get("presentacion_id")}
    presentaciones = (
        {
            p.id: p
            for p in session.scalars(
                select(Presentacion).where(Presentacion.id.in_(ids_presentacion))
            )
        }
        if ids_presentacion
        else {}
    )
    productos = {
        p.id: p
        for p in session.scalars(
            select(Producto).where(Producto.id.in_({v.producto_id for v in variantes.values()}))
        )
    }
    errores: dict[int, dict] = {}
    lineas: list[Linea] = []
    for indice, item in enumerate(items):
        variante = variantes.get(item["variante_id"])
        if variante is None:
            errores[indice] = {"variante_id": ["La variante no existe."]}
            continue
        if not permitir_inactivos and (
            not variante.activo
            or (exigir_producto_activo and not productos[variante.producto_id].activo)
        ):
            errores[indice] = {"variante_id": ["El producto o la variante están desactivados."]}
            continue
        presentacion = None
        cantidad_presentacion = None
        if item.get("presentacion_id"):
            presentacion = presentaciones.get(item["presentacion_id"])
            if presentacion is None or presentacion.variante_id != variante.id:
                errores[indice] = {
                    "presentacion_id": ["La presentación no corresponde a esta variante."]
                }
                continue
            if not presentacion.activo and not permitir_inactivos:
                errores[indice] = {"presentacion_id": ["La presentación está desactivada."]}
                continue
            cantidad_presentacion = item["cantidad_presentacion"]
            cantidad = cantidad_presentacion * presentacion.factor
        else:
            cantidad = item["cantidad"]
        if cantidad > MAX_STOCK:
            errores[indice] = {"cantidad": [f"Máximo {MAX_STOCK} unidades por ítem."]}
            continue
        lineas.append(Linea(indice, variante, presentacion, cantidad_presentacion, cantidad))
    if errores:
        # Además del detalle por ítem, el mensaje nombra cada producto (se lee en pantalla).
        motivos = []
        for indice, campos in errores.items():
            variante = variantes.get(items[indice]["variante_id"])
            nombre = variante.sku if variante else f"ítem {indice + 1}"
            motivos.append(f"{nombre}: {next(iter(campos.values()))[0]}")
        raise ValidacionError(
            "Revisá los productos. " + " ".join(motivos), details={"campos": {"items": errores}}
        )
    return lineas


# ------------------------------------------------------------------ listas y escalas
def lista_activa(session: Session, lista_id: int) -> ListaPrecios:
    lista = session.get(ListaPrecios, lista_id)
    if lista is None or not lista.activo:
        raise ValidacionError(
            details={"campos": {"lista_id": ["La lista de precios no existe o está desactivada."]}}
        )
    return lista


def resolver_lista(
    session: Session,
    *,
    lista_id: int | None,
    cliente,
    puede_elegir: bool,
) -> ListaPrecios | None:
    """Lista elegida a mano (con permiso) o la del cliente; None = precio base."""
    if lista_id is not None:
        if not puede_elegir:
            raise PermisoDenegadoError(
                "Elegir una lista de precios a mano requiere el permiso precios.editar. "
                "La lista se toma de la ficha del cliente."
            )
        return lista_activa(session, lista_id)
    if cliente is not None and cliente.lista_precio_id:
        lista = session.get(ListaPrecios, cliente.lista_precio_id)
        if lista is not None and lista.activo:
            return lista
    return None


def escalas_de(session: Session, lista_id: int, variante_ids: set[int]) -> dict[int, list]:
    """{variante_id: [(cantidad_minima, precio), ...] de mayor a menor} en UNA consulta."""
    escalas: dict[int, list] = {}
    if not variante_ids:
        return escalas
    for fila in session.execute(
        select(PrecioLista.variante_id, PrecioLista.cantidad_minima, PrecioLista.precio)
        .where(PrecioLista.lista_id == lista_id, PrecioLista.variante_id.in_(variante_ids))
        .order_by(PrecioLista.variante_id, PrecioLista.cantidad_minima.desc())
    ):
        escalas.setdefault(fila.variante_id, []).append((fila.cantidad_minima, fila.precio))
    return escalas


def precio_para(
    variante: Variante, cantidad: int, escalas: list
) -> tuple[Decimal, str, int | None]:
    for minima, precio in escalas:  # ordenadas de mayor a menor cantidad mínima
        if cantidad >= minima:
            return precio, "lista", minima
    return variante.precio_venta, "base", None


def cotizar(
    session: Session,
    lineas: list[Linea],
    *,
    lista: ListaPrecios | None,
    precios_fijos: dict[int, Decimal] | None = None,
) -> Decimal:
    """Completa precio y subtotal de cada línea y devuelve el subtotal (verificado)."""
    escalas = escalas_de(session, lista.id, {ln.variante.id for ln in lineas}) if lista else {}
    for linea in lineas:
        if precios_fijos is not None and linea.variante.id in precios_fijos:
            linea.precio_unitario, linea.origen, linea.escala_desde = (
                precios_fijos[linea.variante.id],
                "pedido",
                None,
            )
        else:
            linea.precio_unitario, linea.origen, linea.escala_desde = precio_para(
                linea.variante, linea.cantidad, escalas.get(linea.variante.id, [])
            )
        linea.subtotal = precision.importe_linea(linea.precio_unitario, linea.cantidad)
    return precision.verificar_rango(precision.sumar(ln.subtotal for ln in lineas), campo="items")


def exigir_total(esperado: Decimal | None, actual: Decimal, mensaje: str) -> None:
    """409 ``total_cambio`` si el importe que vio y aceptó el usuario ya no es el vigente."""
    if esperado is not None and esperado != actual:
        raise ConflictoError(
            mensaje,
            code="total_cambio",
            details={"total_esperado": esperado, "total_actual": actual},
        )


# ------------------------------------------------------------------ ABM de listas
def consulta_listas(activo: bool | None) -> Select[Any]:
    """Listas con la cantidad de escalas de cada una."""
    escalas = (
        select(PrecioLista.lista_id, func.count().label("n"))
        .group_by(PrecioLista.lista_id)
        .subquery()
    )
    listas = select(ListaPrecios, func.coalesce(escalas.c.n, 0)).outerjoin(
        escalas, escalas.c.lista_id == ListaPrecios.id
    )
    if activo is not None:
        listas = listas.where(ListaPrecios.activo.is_(activo))
    return listas.order_by(ListaPrecios.nombre)


def serializar_lista(lista: ListaPrecios, escalas: int | None = None) -> dict:
    datos = {
        "id": lista.id,
        "nombre": lista.nombre,
        "descripcion": lista.descripcion,
        "activo": bool(lista.activo),
    }
    if escalas is not None:
        datos["escalas"] = escalas
    return datos


def _nombre_lista_libre(session: Session, nombre: str, excluir_id: int | None = None) -> None:
    existente = session.scalar(select(ListaPrecios.id).where(ListaPrecios.nombre == nombre))
    if existente and existente != excluir_id:
        raise ValidacionError(
            details={"campos": {"nombre": ["Ya existe una lista con ese nombre."]}}
        )


def crear_lista(session: Session, datos: dict, *, actor_id: int) -> ListaPrecios:
    _nombre_lista_libre(session, datos["nombre"])
    lista = ListaPrecios(nombre=datos["nombre"], descripcion=datos.get("descripcion") or None)
    session.add(lista)
    session.flush()
    auditoria.registrar(
        session, "lista_precios.crear", "lista_precios", lista.id, despues=serializar_lista(lista),
        usuario_id=actor_id,
    )  # fmt: skip
    return lista


def actualizar_lista(
    session: Session, lista_id: int, cambios: dict, *, actor_id: int
) -> ListaPrecios:
    lista = session.get(ListaPrecios, lista_id, with_for_update=True)
    if lista is None:
        raise NoEncontradoError("La lista de precios no existe.")
    antes = serializar_lista(lista)
    if "nombre" in cambios:
        _nombre_lista_libre(session, cambios["nombre"], excluir_id=lista.id)
        lista.nombre = cambios["nombre"]
    if "descripcion" in cambios:
        lista.descripcion = cambios["descripcion"] or None
    if "activo" in cambios:
        lista.activo = cambios["activo"]
    session.flush()
    auditoria.registrar(
        session, "lista_precios.actualizar", "lista_precios", lista.id, antes=antes,
        despues=serializar_lista(lista), usuario_id=actor_id,
    )  # fmt: skip
    return lista


def guardar_escala(session: Session, lista_id: int, datos: dict, *, actor_id: int) -> PrecioLista:
    """Crea o reemplaza el precio de una variante desde cierta cantidad mínima."""
    lista = session.get(ListaPrecios, lista_id, with_for_update=True)
    if lista is None:
        raise NoEncontradoError("La lista de precios no existe.")
    variante = session.get(Variante, datos["variante_id"])
    if variante is None:
        raise ValidacionError(details={"campos": {"variante_id": ["La variante no existe."]}})
    escala = session.scalar(
        select(PrecioLista)
        .where(
            PrecioLista.lista_id == lista.id,
            PrecioLista.variante_id == variante.id,
            PrecioLista.cantidad_minima == datos["cantidad_minima"],
        )
        .with_for_update()
    )
    antes = {"precio": escala.precio} if escala else None
    if escala is None:
        escala = PrecioLista(
            lista_id=lista.id,
            variante_id=variante.id,
            cantidad_minima=datos["cantidad_minima"],
            precio=datos["precio"],
            actualizado_por=actor_id,
        )
        session.add(escala)
    else:
        escala.precio = datos["precio"]
        escala.actualizado_por = actor_id
    session.flush()
    auditoria.registrar(
        session,
        "lista_precios.escala",
        "lista_precios",
        lista.id,
        antes=antes,
        despues={
            "variante_id": variante.id,
            "sku": variante.sku,
            "cantidad_minima": escala.cantidad_minima,
            "precio": escala.precio,
        },
        usuario_id=actor_id,
    )
    return escala


def quitar_escala(session: Session, lista_id: int, escala_id: int, *, actor_id: int) -> None:
    escala = session.get(PrecioLista, escala_id, with_for_update=True)
    if escala is None or escala.lista_id != lista_id:
        raise NoEncontradoError("La escala no existe en esta lista.")
    datos = {
        "variante_id": escala.variante_id,
        "cantidad_minima": escala.cantidad_minima,
        "precio": escala.precio,
    }
    session.delete(escala)
    session.flush()
    auditoria.registrar(
        session, "lista_precios.quitar_escala", "lista_precios", lista_id, antes=datos,
        usuario_id=actor_id,
    )  # fmt: skip


def escalas_de_lista(session: Session, lista_id: int) -> list[dict]:
    filas = session.execute(
        select(PrecioLista, Variante.sku, Variante.precio_venta, Producto.nombre)
        .join(Variante, Variante.id == PrecioLista.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .where(PrecioLista.lista_id == lista_id)
        .order_by(Producto.nombre, Variante.sku, PrecioLista.cantidad_minima)
    ).all()
    return [
        {
            "id": e.id,
            "variante_id": e.variante_id,
            "sku": sku,
            "producto": nombre,
            "cantidad_minima": e.cantidad_minima,
            "precio": e.precio,
            "precio_base": base,
        }
        for e, sku, base, nombre in filas
    ]


# ------------------------------------------------------------------ presentaciones
def serializar_presentacion(p: Presentacion) -> dict:
    return {
        "id": p.id,
        "variante_id": p.variante_id,
        "nombre": p.nombre,
        "factor": p.factor,
        "codigo_barras": p.codigo_barras,
        "activo": bool(p.activo),
    }


def presentaciones_de(session: Session, variante_id: int, *, solo_activas: bool = False) -> list:
    consulta = select(Presentacion).where(Presentacion.variante_id == variante_id)
    if solo_activas:
        consulta = consulta.where(Presentacion.activo.is_(True))
    return [
        serializar_presentacion(p) for p in session.scalars(consulta.order_by(Presentacion.factor))
    ]


def _codigo_libre(session: Session, codigo: str | None, excluir_id: int | None = None) -> None:
    if not codigo:
        return
    en_variante = session.scalar(select(Variante.id).where(Variante.codigo_barras == codigo))
    en_presentacion = session.scalar(
        select(Presentacion.id).where(Presentacion.codigo_barras == codigo)
    )
    if en_variante or (en_presentacion and en_presentacion != excluir_id):
        raise ValidacionError(
            details={"campos": {"codigo_barras": ["Ese código de barras ya está en uso."]}}
        )


def crear_presentacion(
    session: Session, variante_id: int, datos: dict, *, actor_id: int
) -> Presentacion:
    variante = session.get(Variante, variante_id)
    if variante is None:
        raise NoEncontradoError("La variante no existe.")
    if not 2 <= datos["factor"] <= FACTOR_MAXIMO:
        raise ValidacionError(
            details={"campos": {"factor": [f"Entero entre 2 y {FACTOR_MAXIMO} unidades."]}}
        )
    if session.scalar(
        select(Presentacion.id).where(
            Presentacion.variante_id == variante.id, Presentacion.nombre == datos["nombre"]
        )
    ):
        raise ValidacionError(details={"campos": {"nombre": ["Ya existe con ese nombre."]}})
    _codigo_libre(session, datos.get("codigo_barras"))
    presentacion = Presentacion(
        variante_id=variante.id,
        nombre=datos["nombre"],
        factor=datos["factor"],
        codigo_barras=datos.get("codigo_barras") or None,
    )
    session.add(presentacion)
    session.flush()
    auditoria.registrar(
        session, "presentacion.crear", "variante", variante.id,
        despues=serializar_presentacion(presentacion), usuario_id=actor_id,
    )  # fmt: skip
    return presentacion


def actualizar_presentacion(
    session: Session, presentacion_id: int, cambios: dict, *, actor_id: int
) -> Presentacion:
    """El factor no se cambia (las operaciones guardan el suyo): se crea otra presentación."""
    presentacion = session.get(Presentacion, presentacion_id, with_for_update=True)
    if presentacion is None:
        raise NoEncontradoError("La presentación no existe.")
    antes = serializar_presentacion(presentacion)
    if "nombre" in cambios and cambios["nombre"] != presentacion.nombre:
        repetida = session.scalar(
            select(Presentacion.id).where(
                Presentacion.variante_id == presentacion.variante_id,
                Presentacion.nombre == cambios["nombre"],
            )
        )
        if repetida:
            raise ValidacionError(details={"campos": {"nombre": ["Ya existe con ese nombre."]}})
        presentacion.nombre = cambios["nombre"]
    if "codigo_barras" in cambios:
        _codigo_libre(session, cambios["codigo_barras"], excluir_id=presentacion.id)
        presentacion.codigo_barras = cambios["codigo_barras"] or None
    if "activo" in cambios:
        presentacion.activo = cambios["activo"]
    session.flush()
    auditoria.registrar(
        session, "presentacion.actualizar", "variante", presentacion.variante_id, antes=antes,
        despues=serializar_presentacion(presentacion), usuario_id=actor_id,
    )  # fmt: skip
    return presentacion

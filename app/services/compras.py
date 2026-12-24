"""Proveedores y compras.

- Proveedores: nunca se borran (se desactivan). CUIT opcional, validado y único.
- Compras: generan movimientos ``entrada_compra`` con referencia a la compra, asocian
  los productos al proveedor y pueden actualizar el costo de cada variante.
- Un mismo comprobante no puede cargarse dos veces para el mismo proveedor.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import (
    Compra,
    DetalleCompra,
    Producto,
    ProductoProveedor,
    Proveedor,
    Usuario,
    Variante,
)
from app.services import auditoria, numeracion, precios, stock
from app.services.filtros import Periodo, patron_like
from app.services.idempotencia import Operacion
from app.tiempo import ahora_utc
from app.validacion import normalizar_cuit, normalizar_email

CERO = Decimal("0.00")


# ------------------------------------------------------------------ consultas
ORDEN_PROVEEDORES = {"nombre": Proveedor.nombre_comercial}
ORDEN = {"fecha": Compra.fecha, "numero": Compra.numero, "total": Compra.total}


@dataclass(frozen=True)
class Filtros:
    proveedor_id: int | None = None
    nro_comprobante: str = ""
    estado: str | None = None
    periodo: Periodo = Periodo()


def consulta(filtros: Filtros, *, orden: list[ColumnElement[Any]]) -> Select[Any]:
    """Compras con el nombre del proveedor y la cantidad de ítems."""
    lineas = (
        select(DetalleCompra.compra_id, func.count().label("cantidad_items"))
        .group_by(DetalleCompra.compra_id)
        .subquery()
    )
    compras = (
        select(Compra, Proveedor.nombre_comercial, lineas.c.cantidad_items)
        .join(Proveedor, Proveedor.id == Compra.proveedor_id)
        .join(lineas, lineas.c.compra_id == Compra.id)
    )
    if filtros.proveedor_id is not None:
        compras = compras.where(Compra.proveedor_id == filtros.proveedor_id)
    if filtros.nro_comprobante:
        compras = compras.where(Compra.nro_comprobante == filtros.nro_comprobante)
    if filtros.estado:
        compras = compras.where(Compra.estado == filtros.estado)
    return filtros.periodo.filtrar(compras, Compra.fecha).order_by(*orden, Compra.id.desc())


def consulta_proveedores(
    texto: str, activo: bool | None, *, orden: list[ColumnElement[Any]]
) -> Select[Any]:
    proveedores = select(Proveedor)
    if texto:
        patron = patron_like(texto)
        proveedores = proveedores.where(
            or_(
                Proveedor.nombre_comercial.like(patron, escape="\\"),
                Proveedor.razon_social.like(patron, escape="\\"),
                Proveedor.cuit == texto.replace("-", ""),
            )
        )
    if activo is not None:
        proveedores = proveedores.where(Proveedor.activo.is_(activo))
    return proveedores.order_by(*orden, Proveedor.id)


# ------------------------------------------------------------------ proveedores
def serializar_proveedor(proveedor: Proveedor) -> dict:
    return {
        "id": proveedor.id,
        "nombre_comercial": proveedor.nombre_comercial,
        "razon_social": proveedor.razon_social,
        "cuit": proveedor.cuit,
        "telefono": proveedor.telefono,
        "email": proveedor.email,
        "direccion": proveedor.direccion,
        "notas": proveedor.notas,
        "activo": bool(proveedor.activo),
    }


def _normalizar_datos(session: Session, datos: dict, excluir_id: int | None = None) -> dict:
    errores: dict[str, list[str]] = {}
    datos = dict(datos)
    if datos.get("cuit"):
        cuit = normalizar_cuit(datos["cuit"])
        if cuit is None:
            errores["cuit"] = ["CUIT inválido (11 dígitos con dígito verificador correcto)."]
        else:
            consulta = select(Proveedor.id).where(Proveedor.cuit == cuit)
            if excluir_id is not None:
                consulta = consulta.where(Proveedor.id != excluir_id)
            if session.scalar(consulta) is not None:
                errores["cuit"] = ["Ya existe un proveedor con ese CUIT."]
            datos["cuit"] = cuit
    elif "cuit" in datos:
        datos["cuit"] = None
    if datos.get("email"):
        email = normalizar_email(datos["email"])
        if email is None:
            errores["email"] = ["Email inválido."]
        datos["email"] = email
    if errores:
        raise ValidacionError(details={"campos": errores})
    return {k: (v if v != "" else None) for k, v in datos.items()}


def crear_proveedor(session: Session, datos: dict, *, actor_id: int) -> Proveedor:
    proveedor = Proveedor(**_normalizar_datos(session, datos))
    session.add(proveedor)
    session.flush()
    session.refresh(proveedor)
    auditoria.registrar(
        session,
        "proveedor.crear",
        "proveedor",
        proveedor.id,
        despues=serializar_proveedor(proveedor),
        usuario_id=actor_id,
    )
    return proveedor


def _bloquear_proveedor(session: Session, proveedor_id: int) -> Proveedor:
    proveedor = session.get(Proveedor, proveedor_id, with_for_update=True, populate_existing=True)
    if proveedor is None:
        raise NoEncontradoError("El proveedor no existe.")
    return proveedor


def actualizar_proveedor(
    session: Session, proveedor_id: int, cambios: dict, *, actor_id: int
) -> Proveedor:
    proveedor = _bloquear_proveedor(session, proveedor_id)
    antes = serializar_proveedor(proveedor)
    for campo, valor in _normalizar_datos(session, cambios, excluir_id=proveedor.id).items():
        setattr(proveedor, campo, valor)
    session.flush()
    session.refresh(proveedor)
    auditoria.registrar(
        session,
        "proveedor.actualizar",
        "proveedor",
        proveedor.id,
        antes=antes,
        despues=serializar_proveedor(proveedor),
        usuario_id=actor_id,
    )
    return proveedor


def asociar_producto(
    session: Session, proveedor_id: int, producto_id: int, codigo: str | None, *, actor_id: int
) -> None:
    _bloquear_proveedor(session, proveedor_id)
    if session.get(Producto, producto_id) is None:
        raise ValidacionError(details={"campos": {"producto_id": ["El producto no existe."]}})
    existente = session.get(ProductoProveedor, (producto_id, proveedor_id))
    if existente is None:
        session.add(
            ProductoProveedor(
                producto_id=producto_id, proveedor_id=proveedor_id, codigo_proveedor=codigo
            )
        )
    else:
        existente.codigo_proveedor = codigo
    auditoria.registrar(
        session,
        "proveedor.asociar_producto",
        "proveedor",
        proveedor_id,
        despues={"producto_id": producto_id, "codigo_proveedor": codigo},
        usuario_id=actor_id,
    )


def desasociar_producto(
    session: Session, proveedor_id: int, producto_id: int, *, actor_id: int
) -> None:
    _bloquear_proveedor(session, proveedor_id)
    existente = session.get(ProductoProveedor, (producto_id, proveedor_id))
    if existente is None:
        raise NoEncontradoError("El producto no está asociado a este proveedor.")
    session.delete(existente)
    auditoria.registrar(
        session,
        "proveedor.desasociar_producto",
        "proveedor",
        proveedor_id,
        antes={"producto_id": producto_id},
        usuario_id=actor_id,
    )


def productos_del_proveedor(session: Session, proveedor_id: int) -> list[dict]:
    filas = session.execute(
        select(Producto.id, Producto.nombre, ProductoProveedor.codigo_proveedor, Producto.activo)
        .join(ProductoProveedor, ProductoProveedor.producto_id == Producto.id)
        .where(ProductoProveedor.proveedor_id == proveedor_id)
        .order_by(Producto.nombre)
    ).all()
    return [
        {
            "id": f.id,
            "nombre": f.nombre,
            "codigo_proveedor": f.codigo_proveedor,
            "activo": bool(f.activo),
        }
        for f in filas
    ]


# ------------------------------------------------------------------ compras
def _proveedor_activo(session: Session, proveedor_id: int) -> Proveedor:
    proveedor = session.get(Proveedor, proveedor_id)
    if proveedor is None or not proveedor.activo:
        raise ValidacionError(
            details={"campos": {"proveedor_id": ["El proveedor no existe o está desactivado."]}}
        )
    return proveedor


def _exigir_comprobante_nuevo(session: Session, proveedor_id: int, comprobante: str | None) -> None:
    if not comprobante:
        return
    anterior = session.scalar(
        select(Compra).where(
            Compra.proveedor_id == proveedor_id, Compra.nro_comprobante == comprobante
        )
    )
    if anterior is None:
        return
    aviso = (
        "Ese comprobante ya fue cargado para este proveedor en la compra "
        f"{numeracion.formatear('C', anterior.numero)}."
    )
    if anterior.estado == "anulada":
        aviso += f" Está anulada: para cargarlo de nuevo, escribilo como «{comprobante[:46]} bis»."
    raise ValidacionError(details={"campos": {"nro_comprobante": [aviso]}})


def _ingresar_linea(
    session: Session, compra: Compra, linea: precios.Linea, costo: Decimal, importe: Decimal
) -> None:
    """Detalle de la compra y entrada de stock, con la variante ya bloqueada."""
    session.add(
        DetalleCompra(
            compra_id=compra.id,
            variante_id=linea.variante.id,
            cantidad=linea.cantidad,
            costo_unitario=costo,
            subtotal=importe,
            presentacion_id=linea.presentacion.id if linea.presentacion else None,
            cantidad_presentacion=linea.cantidad_presentacion,
            factor=linea.factor,
        )
    )
    comprobante = compra.nro_comprobante
    stock.registrar_movimiento(
        session,
        variante_id=linea.variante.id,
        tipo="entrada_compra",
        cantidad=linea.cantidad,
        motivo=f"Compra {numeracion.formatear('C', compra.numero)}"
        + (f" (comprobante {comprobante})" if comprobante else ""),
        usuario_id=compra.usuario_id,
        clave_idempotencia=f"compra:{compra.id}:{linea.variante.id}",
        referencia_tipo="compra",
        referencia_id=compra.id,
    )


def _actualizar_costo(variante: Variante, costo: Decimal) -> dict | None:
    """Cambia el costo de catálogo y devuelve el cambio para la auditoría, si lo hubo."""
    if variante.precio_compra == costo:
        return None
    cambio = {"variante_id": variante.id, "antes": variante.precio_compra, "despues": costo}
    variante.precio_compra = costo
    return cambio


def _asociar_al_proveedor(session: Session, producto_ids: set[int], proveedor_id: int) -> None:
    asociados = session.scalars(
        select(ProductoProveedor.producto_id).where(
            ProductoProveedor.proveedor_id == proveedor_id,
            ProductoProveedor.producto_id.in_(producto_ids),
        )
    )
    for producto_id in sorted(producto_ids.difference(asociados)):
        session.add(ProductoProveedor(producto_id=producto_id, proveedor_id=proveedor_id))


def crear_compra(session: Session, datos: dict, operacion: Operacion) -> Compra:
    proveedor = _proveedor_activo(session, datos["proveedor_id"])
    comprobante = datos.get("nro_comprobante") or None
    _exigir_comprobante_nuevo(session, proveedor.id, comprobante)

    items = datos["items"]
    variantes = stock.bloquear_variantes(session, [i["variante_id"] for i in items])
    # Presentaciones (bultos) -> unidades base exactas; el costo es siempre por unidad base.
    lineas = precios.lineas_desde_items(session, items, variantes, exigir_producto_activo=False)
    costos = {ln.indice: items[ln.indice]["costo_unitario"] for ln in lineas}
    importes = {ln.indice: precision.importe_linea(costos[ln.indice], ln.cantidad) for ln in lineas}
    total = precision.verificar_rango(precision.sumar(importes.values()), campo="items")

    compra = Compra(
        numero=numeracion.siguiente_numero(session, "compra"),
        proveedor_id=proveedor.id,
        usuario_id=operacion.usuario_id,
        fecha=ahora_utc(),
        nro_comprobante=comprobante,
        total=total,
        notas=datos.get("notas") or None,
        clave_idempotencia=operacion.clave,
        hash_payload=operacion.hash_payload,
    )
    session.add(compra)
    session.flush()

    cambios_de_costo = []
    for linea in sorted(lineas, key=lambda ln: ln.variante.id):
        costo = costos[linea.indice]
        _ingresar_linea(session, compra, linea, costo, importes[linea.indice])
        if datos.get("actualizar_costos"):
            cambios_de_costo.append(_actualizar_costo(linea.variante, costo))
    _asociar_al_proveedor(session, {ln.variante.producto_id for ln in lineas}, proveedor.id)
    session.flush()
    auditoria.registrar(
        session,
        "compra.crear",
        "compra",
        compra.id,
        despues={
            "numero": compra.numero,
            "proveedor_id": proveedor.id,
            "nro_comprobante": comprobante,
            "total": total,
            "items": len(items),
            "costos_actualizados": [c for c in cambios_de_costo if c],
        },
        usuario_id=operacion.usuario_id,
    )
    return compra


def anular_compra(session: Session, compra_id: int, motivo: str, *, usuario_id: int) -> Compra:
    """Anula una compra devolviendo al proveedor lo que entró (movimientos compensatorios).

    - Todo o nada: si alguna variante ya no tiene en stock lo que entró con esta compra
      (se vendió o se ajustó), no se anula nada y se informa 409 ``stock_insuficiente``
      con el detalle de lo disponible.
    - Cada devolución es un movimiento ``devolucion_proveedor`` con referencia a la
      compra: el historial muestra la entrada y su reversión, nunca se borra nada.
    - El costo de las variantes (si la compra lo actualizó) no se revierte: es un dato de
      catálogo que se corrige editando el producto.
    """
    compra = session.execute(
        select(Compra)
        .where(Compra.id == compra_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if compra is None:
        raise NoEncontradoError("La compra no existe.")
    if compra.estado == "anulada":
        raise ConflictoError("La compra ya está anulada.", code="compra_ya_anulada")

    cantidades: dict[int, int] = {}
    for detalle in session.scalars(
        select(DetalleCompra).where(DetalleCompra.compra_id == compra.id)
    ):
        cantidades[detalle.variante_id] = cantidades.get(detalle.variante_id, 0) + detalle.cantidad
    variantes = stock.bloquear_variantes(session, list(cantidades))
    faltantes = [
        {
            "variante_id": vid,
            "sku": variantes[vid].sku,
            "comprado": cantidad,
            "disponible": variantes[vid].stock_actual,
        }
        for vid, cantidad in sorted(cantidades.items())
        if variantes[vid].stock_actual < cantidad
    ]
    if faltantes:
        raise ConflictoError(
            "No se puede anular: parte de lo que entró con esta compra ya salió del stock "
            "(vendido o ajustado).",
            code="stock_insuficiente",
            details={"items": faltantes},
        )

    comprobante = numeracion.formatear("C", compra.numero)
    for variante_id, cantidad in sorted(cantidades.items()):
        stock.registrar_movimiento(
            session,
            variante_id=variante_id,
            tipo="devolucion_proveedor",
            cantidad=cantidad,
            motivo=f"Anulación {comprobante}: {motivo}",
            usuario_id=usuario_id,
            clave_idempotencia=f"anulacion_compra:{compra.id}:{variante_id}",
            referencia_tipo="compra",
            referencia_id=compra.id,
        )
    compra.estado = "anulada"
    compra.anulada_por = usuario_id
    compra.anulada_en = ahora_utc()
    compra.motivo_anulacion = motivo
    session.flush()
    auditoria.registrar(
        session,
        "compra.anular",
        "compra",
        compra.id,
        antes={"estado": "confirmada"},
        despues={"estado": "anulada", "motivo": motivo, "numero": compra.numero},
        usuario_id=usuario_id,
    )
    return compra


def serializar_compra(session: Session, compra: Compra) -> dict:
    """Incluye costos: solo para quien tiene compras.ver."""
    filas = session.execute(
        select(DetalleCompra, Variante.sku, Producto.nombre)
        .join(Variante, Variante.id == DetalleCompra.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .where(DetalleCompra.compra_id == compra.id)
        .order_by(DetalleCompra.id)
    ).all()
    proveedor = session.get(Proveedor, compra.proveedor_id)
    usuario = session.get(Usuario, compra.usuario_id)
    return {
        "id": compra.id,
        "numero": compra.numero,
        "comprobante_interno": numeracion.formatear("C", compra.numero),
        "nro_comprobante": compra.nro_comprobante,
        "fecha": compra.fecha,
        "estado": compra.estado,
        "proveedor": {"id": proveedor.id, "nombre_comercial": proveedor.nombre_comercial},
        "usuario": {"id": usuario.id, "nombre": usuario.nombre},
        "total": compra.total,
        "notas": compra.notas,
        "anulacion": (
            {"en": compra.anulada_en, "motivo": compra.motivo_anulacion}
            if compra.estado == "anulada"
            else None
        ),
        "items": [
            {
                "variante_id": d.variante_id,
                "sku": sku,
                "producto": nombre,
                "cantidad": d.cantidad,
                "costo_unitario": d.costo_unitario,
                "subtotal": d.subtotal,
            }
            for d, sku, nombre in filas
        ],
    }


def serializar_compra_sin_costos(compra: Compra, cantidad_items: int) -> dict:
    """Confirmación para quien registra pero no puede ver costos (empleado)."""
    return {
        "id": compra.id,
        "numero": compra.numero,
        "comprobante_interno": numeracion.formatear("C", compra.numero),
        "nro_comprobante": compra.nro_comprobante,
        "fecha": compra.fecha,
        "items": cantidad_items,
    }


def resumen_compras_proveedor(session: Session, proveedor_id: int) -> dict:
    fila = session.execute(
        select(
            func.count(Compra.id), func.coalesce(func.sum(Compra.total), 0), func.max(Compra.fecha)
        ).where(Compra.proveedor_id == proveedor_id, Compra.estado == "confirmada")
    ).one()
    return {
        "cantidad": int(fila[0]),
        "total": precision.dinero(fila[1]),
        "ultima": fila[2],
    }

"""Clientes (mayoristas o habituales). No se borran: se desactivan.

- CUIT opcional; si se informa, se valida el dígito verificador y no puede repetirse.
- Condición comercial: ``contado`` o ``cuenta_corriente`` (solo estos pueden comprar a
  cuenta corriente) y límite de crédito opcional.
- Lista de precios opcional: es la que se aplica al venderle o cotizarle.
- La ficha nunca incluye costos ni márgenes.
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import NoEncontradoError, ValidacionError
from app.models import Cliente, ListaPrecios
from app.services import auditoria
from app.services.catalogo import patron_like
from app.validacion import normalizar_cuit, normalizar_email

CAMPOS_TEXTO = ("nombre", "razon_social", "telefono", "direccion", "notas")


def serializar(cliente: Cliente, lista: ListaPrecios | None = None) -> dict:
    return {
        "id": cliente.id,
        "nombre": cliente.nombre,
        "razon_social": cliente.razon_social,
        "cuit": cliente.cuit,
        "telefono": cliente.telefono,
        "email": cliente.email,
        "direccion": cliente.direccion,
        "condicion": cliente.condicion,
        "limite_credito": cliente.limite_credito,
        "lista_precio": {"id": lista.id, "nombre": lista.nombre} if lista else None,
        "notas": cliente.notas,
        "activo": bool(cliente.activo),
    }


def serializar_con_lista(session: Session, cliente: Cliente) -> dict:
    lista = session.get(ListaPrecios, cliente.lista_precio_id) if cliente.lista_precio_id else None
    return serializar(cliente, lista)


def _normalizar(session: Session, datos: dict, *, excluir_id: int | None = None) -> dict:
    errores: dict[str, list[str]] = {}
    limpio = {k: (datos[k] or None) for k in CAMPOS_TEXTO if k in datos}
    if "cuit" in datos:
        cuit = (datos["cuit"] or "").strip()
        if cuit:
            normalizado = normalizar_cuit(cuit)
            if normalizado is None:
                errores["cuit"] = ["CUIT inválido (11 dígitos con dígito verificador correcto)."]
            else:
                otro = session.scalar(select(Cliente.id).where(Cliente.cuit == normalizado))
                if otro and otro != excluir_id:
                    errores["cuit"] = ["Ya hay un cliente con ese CUIT."]
                limpio["cuit"] = normalizado
        else:
            limpio["cuit"] = None
    if "email" in datos:
        email = (datos["email"] or "").strip()
        if email and normalizar_email(email) is None:
            errores["email"] = ["Email inválido."]
        limpio["email"] = normalizar_email(email) if email else None
    if "lista_precio_id" in datos:
        lista_id = datos["lista_precio_id"]
        if lista_id is not None:
            lista = session.get(ListaPrecios, lista_id)
            if lista is None or not lista.activo:
                errores["lista_precio_id"] = ["La lista de precios no existe o está desactivada."]
        limpio["lista_precio_id"] = lista_id
    for campo in ("condicion", "limite_credito", "activo"):
        if campo in datos:
            limpio[campo] = datos[campo]
    if errores:
        raise ValidacionError(details={"campos": errores})
    return limpio


def crear(session: Session, datos: dict, *, actor_id: int) -> Cliente:
    cliente = Cliente(**_normalizar(session, datos))
    session.add(cliente)
    session.flush()
    auditoria.registrar(
        session, "cliente.crear", "cliente", cliente.id,
        despues=serializar_con_lista(session, cliente), usuario_id=actor_id,
    )  # fmt: skip
    return cliente


def bloquear(session: Session, cliente_id: int) -> Cliente:
    cliente = session.execute(
        select(Cliente)
        .where(Cliente.id == cliente_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if cliente is None:
        raise NoEncontradoError("El cliente no existe.")
    return cliente


def actualizar(session: Session, cliente_id: int, cambios: dict, *, actor_id: int) -> Cliente:
    cliente = bloquear(session, cliente_id)
    antes = serializar_con_lista(session, cliente)
    for campo, valor in _normalizar(session, cambios, excluir_id=cliente.id).items():
        setattr(cliente, campo, valor)
    session.flush()
    auditoria.registrar(
        session, "cliente.actualizar", "cliente", cliente.id, antes=antes,
        despues=serializar_con_lista(session, cliente), usuario_id=actor_id,
    )  # fmt: skip
    return cliente


def activo_o_error(session: Session, cliente_id: int | None, *, campo: str = "cliente_id"):
    if cliente_id is None:
        return None
    cliente = session.get(Cliente, cliente_id)
    if cliente is None or not cliente.activo:
        raise ValidacionError(
            details={"campos": {campo: ["El cliente no existe o está desactivado."]}}
        )
    return cliente


def consulta(texto: str = "", activo: str = "1", condicion: str | None = None):
    consulta = select(Cliente)
    if texto:
        patron = patron_like(texto)
        consulta = consulta.where(
            or_(
                Cliente.nombre.like(patron, escape="\\"),
                Cliente.razon_social.like(patron, escape="\\"),
                Cliente.cuit == texto.replace("-", ""),
            )
        )
    if activo in ("0", "1"):
        consulta = consulta.where(Cliente.activo.is_(activo == "1"))
    if condicion:
        consulta = consulta.where(Cliente.condicion == condicion)
    return consulta

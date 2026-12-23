"""Cuenta corriente de clientes: saldos, cobros e imputaciones.

- Debe: ventas CONFIRMADAS con medio de pago ``cuenta_corriente``.
- Haber: cobros CONFIRMADOS. Un cobro se imputa a una o más ventas (por defecto, a las
  más antiguas primero); lo que sobra queda como saldo a favor del cliente.
- Pendiente de una venta = total − lo imputado por cobros confirmados. Nunca se imputa
  más que el pendiente (las ventas se bloquean con ``FOR UPDATE`` mientras se imputa).
- Anular un cobro no borra nada: sus imputaciones dejan de contar y la deuda reaparece.
- Una venta con cobros imputados no se puede anular (services/ventas.anular_venta).
- Nada de esto mueve stock ni expone costos.
Orden de bloqueos: (variantes ->) cliente -> ventas y cobros -> secuencia. Todo lo que cambia
una deuda (venta a cuenta, cobro y sus anulaciones) bloquea primero al cliente.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import Select, case, func, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import Cliente, Cobro, Imputacion, Usuario, Venta
from app.services import auditoria, clientes, numeracion
from app.services.filtros import Periodo
from app.tiempo import ahora_utc

CERO = Decimal("0.00")


def imputado_por_venta(session: Session, venta_ids) -> dict[int, Decimal]:
    ids = list(venta_ids)
    if not ids:
        return {}
    filas = session.execute(
        select(Imputacion.venta_id, func.sum(Imputacion.importe))
        .join(Cobro, Cobro.id == Imputacion.cobro_id)
        .where(Cobro.estado == "confirmado", Imputacion.venta_id.in_(ids))
        .group_by(Imputacion.venta_id)
    )
    return {vid: precision.dinero(total) for vid, total in filas}


def _total_ventas(session: Session, cliente_id: int) -> Decimal:
    return precision.dinero(
        session.scalar(
            select(func.coalesce(func.sum(Venta.total), 0)).where(
                Venta.cliente_id == cliente_id,
                Venta.metodo_pago == "cuenta_corriente",
                Venta.estado == "confirmada",
            )
        )
    )


def _total_cobros(session: Session, cliente_id: int) -> Decimal:
    return precision.dinero(
        session.scalar(
            select(func.coalesce(func.sum(Cobro.importe), 0)).where(
                Cobro.cliente_id == cliente_id, Cobro.estado == "confirmado"
            )
        )
    )


def saldo_cliente(session: Session, cliente_id: int) -> Decimal:
    """Positivo: el cliente debe. Negativo: tiene saldo a favor."""
    return _total_ventas(session, cliente_id) - _total_cobros(session, cliente_id)


def ventas_pendientes(session: Session, cliente_id: int, *, bloquear: bool = False) -> list[dict]:
    """Ventas con deuda. Con ``bloquear`` (cliente ya bloqueado) solo se bloquean esas.

    MySQL descarta las ya cobradas: un cliente con años de historia no obliga a traer ni a
    bloquear todas sus ventas en cada cobro.
    """
    cobrado = func.coalesce(
        func.sum(case((Cobro.estado == "confirmado", Imputacion.importe), else_=0)), 0
    )
    con_deuda = session.scalars(
        select(Venta.id)
        .outerjoin(Imputacion, Imputacion.venta_id == Venta.id)
        .outerjoin(Cobro, Cobro.id == Imputacion.cobro_id)
        .where(
            Venta.cliente_id == cliente_id,
            Venta.metodo_pago == "cuenta_corriente",
            Venta.estado == "confirmada",
        )
        .group_by(Venta.id, Venta.total)
        .having(Venta.total > cobrado)
    ).all()
    if not con_deuda:
        return []
    consulta = (
        select(Venta)
        .where(Venta.id.in_(con_deuda), Venta.estado == "confirmada")
        .order_by(Venta.fecha, Venta.id)
    )
    if bloquear:
        consulta = consulta.with_for_update().execution_options(populate_existing=True)
    ventas = session.scalars(consulta).all()
    imputado = imputado_por_venta(session, [v.id for v in ventas])
    pendientes = []
    for venta in ventas:
        pendiente = venta.total - imputado.get(venta.id, CERO)
        if pendiente > 0:
            pendientes.append(
                {
                    "venta_id": venta.id,
                    "comprobante": numeracion.formatear("V", venta.numero),
                    "fecha": venta.fecha,
                    "total": venta.total,
                    "cobrado": imputado.get(venta.id, CERO),
                    "pendiente": precision.dinero(pendiente),
                }
            )
    return pendientes


def resumen(session: Session, cliente: Cliente) -> dict:
    debe, haber = _total_ventas(session, cliente.id), _total_cobros(session, cliente.id)
    saldo = debe - haber
    return {
        "cliente_id": cliente.id,
        "ventas_a_cuenta": debe,
        "cobros": haber,
        "saldo": saldo,
        "limite_credito": cliente.limite_credito,
        "credito_disponible": (
            max(cliente.limite_credito - saldo, CERO)
            if cliente.limite_credito is not None
            else None
        ),
        "pendientes": ventas_pendientes(session, cliente.id),
    }


def registrar_cobro(
    session: Session, datos: dict, *, usuario_id: int, clave: str, hash_payload: str
) -> Cobro:
    cliente = clientes.bloquear(session, datos["cliente_id"])
    importe = datos["importe"]
    if importe <= 0:
        raise ValidacionError(details={"campos": {"importe": ["Debe ser mayor que cero."]}})
    pendientes = {p["venta_id"]: p for p in ventas_pendientes(session, cliente.id, bloquear=True)}

    pedidas = datos.get("imputaciones")
    imputaciones: list[tuple[int, Decimal]] = []
    if pedidas:
        errores: dict[int, dict] = {}
        for i, imp in enumerate(pedidas):
            pendiente = pendientes.get(imp["venta_id"])
            if pendiente is None:
                errores[i] = {
                    "venta_id": ["No es una venta a cuenta corriente pendiente de este cliente."]
                }
            elif imp["importe"] <= 0 or imp["importe"] > pendiente["pendiente"]:
                errores[i] = {
                    "importe": [
                        f"Entre 0,01 y el pendiente de la venta ({pendiente['pendiente']})."
                    ]
                }
            else:
                imputaciones.append((imp["venta_id"], imp["importe"]))
        if errores:
            raise ValidacionError(details={"campos": {"imputaciones": errores}})
        if len({v for v, _ in imputaciones}) != len(imputaciones):
            raise ValidacionError(details={"campos": {"imputaciones": ["Hay ventas repetidas."]}})
        if precision.sumar(i for _, i in imputaciones) > importe:
            raise ValidacionError(
                details={"campos": {"imputaciones": ["Lo imputado supera el importe del cobro."]}}
            )
    else:
        restante = importe  # automático: a las ventas más antiguas primero
        for venta_id, pendiente in pendientes.items():
            if restante <= 0:
                break
            aplicado = min(restante, pendiente["pendiente"])
            imputaciones.append((venta_id, aplicado))
            restante -= aplicado

    cobro = Cobro(
        numero=numeracion.siguiente_numero(session, "cobro"),
        cliente_id=cliente.id,
        usuario_id=usuario_id,
        fecha=ahora_utc(),
        importe=importe,
        metodo_pago=datos["metodo_pago"],
        referencia=datos.get("referencia") or None,
        notas=datos.get("notas") or None,
        clave_idempotencia=clave,
        hash_payload=hash_payload,
    )
    session.add(cobro)
    session.flush()
    for venta_id, aplicado in imputaciones:
        session.add(Imputacion(cobro_id=cobro.id, venta_id=venta_id, importe=aplicado))
    session.flush()
    auditoria.registrar(
        session,
        "cobro.crear",
        "cobro",
        cobro.id,
        despues={
            "numero": cobro.numero,
            "cliente_id": cliente.id,
            "importe": importe,
            "metodo_pago": cobro.metodo_pago,
            "imputaciones": [{"venta_id": v, "importe": i} for v, i in imputaciones],
        },
        usuario_id=usuario_id,
    )
    return cobro


def anular_cobro(session: Session, cobro_id: int, motivo: str, *, usuario_id: int) -> Cobro:
    cliente_id = session.scalar(select(Cobro.cliente_id).where(Cobro.id == cobro_id))
    if cliente_id is not None:
        clientes.bloquear(session, cliente_id)
    cobro = session.execute(
        select(Cobro)
        .where(Cobro.id == cobro_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if cobro is None:
        raise NoEncontradoError("El cobro no existe.")
    if cobro.estado == "anulado":
        raise ConflictoError("El cobro ya está anulado.", code="cobro_ya_anulado")
    cobro.estado = "anulado"
    cobro.anulado_por = usuario_id
    cobro.anulado_en = ahora_utc()
    cobro.motivo_anulacion = motivo
    session.flush()
    auditoria.registrar(
        session, "cobro.anular", "cobro", cobro.id, antes={"estado": "confirmado"},
        despues={"estado": "anulado", "motivo": motivo, "importe": cobro.importe},
        usuario_id=usuario_id,
    )  # fmt: skip
    return cobro


def consulta_cobros(*, cliente_id: int | None, estado: str | None, periodo: Periodo) -> Select[Any]:
    cobros = select(Cobro)
    if cliente_id:
        cobros = cobros.where(Cobro.cliente_id == cliente_id)
    if estado:
        cobros = cobros.where(Cobro.estado == estado)
    return periodo.filtrar(cobros, Cobro.fecha).order_by(Cobro.numero.desc())


def serializar_cobro(session: Session, cobro: Cobro) -> dict:
    return serializar_cobros(session, [cobro])[0]


def serializar_cobros(session: Session, cobros: list[Cobro]) -> list[dict]:
    """Una página de cobros con dos consultas en total, no dos por cobro."""
    imputaciones: dict[int, list] = {c.id: [] for c in cobros}
    if not cobros:
        return []
    for fila in session.execute(
        select(Imputacion.cobro_id, Imputacion.venta_id, Imputacion.importe, Venta.numero)
        .join(Venta, Venta.id == Imputacion.venta_id)
        .where(Imputacion.cobro_id.in_(imputaciones))
        .order_by(Imputacion.id)
    ):
        imputaciones[fila.cobro_id].append(fila)
    usuarios = dict(
        session.execute(
            select(Usuario.id, Usuario.nombre).where(Usuario.id.in_({c.usuario_id for c in cobros}))
        ).all()
    )
    return [_serializar_cobro(c, imputaciones[c.id], usuarios[c.usuario_id]) for c in cobros]


def _serializar_cobro(cobro: Cobro, imputaciones: list, usuario: str) -> dict:
    imputado = precision.sumar(i.importe for i in imputaciones)
    return {
        "id": cobro.id,
        "numero": cobro.numero,
        "comprobante": numeracion.formatear("R", cobro.numero),
        "cliente_id": cobro.cliente_id,
        "fecha": cobro.fecha,
        "importe": cobro.importe,
        "metodo_pago": cobro.metodo_pago,
        "referencia": cobro.referencia,
        "notas": cobro.notas,
        "estado": cobro.estado,
        "usuario": {"id": cobro.usuario_id, "nombre": usuario},
        "imputaciones": [
            {
                "venta_id": i.venta_id,
                "comprobante": numeracion.formatear("V", i.numero),
                "importe": i.importe,
            }
            for i in imputaciones
        ],
        "a_cuenta": precision.dinero(cobro.importe - imputado),
        "anulacion": (
            {"en": cobro.anulado_en, "motivo": cobro.motivo_anulacion}
            if cobro.estado == "anulado"
            else None
        ),
    }


def estado_de_cuenta(session: Session, cliente_id: int, *, limite: int = 200) -> list[dict]:
    """Movimientos de la cuenta (ventas a cuenta y cobros confirmados) con saldo acumulado."""
    ventas = session.execute(
        select(Venta.id, Venta.numero, Venta.fecha, Venta.total).where(
            Venta.cliente_id == cliente_id,
            Venta.metodo_pago == "cuenta_corriente",
            Venta.estado == "confirmada",
        )
    ).all()
    cobros = session.execute(
        select(Cobro.id, Cobro.numero, Cobro.fecha, Cobro.importe).where(
            Cobro.cliente_id == cliente_id, Cobro.estado == "confirmado"
        )
    ).all()
    movimientos = [
        {"fecha": v.fecha, "tipo": "venta", "id": v.id,
         "comprobante": numeracion.formatear("V", v.numero), "debe": v.total, "haber": CERO}
        for v in ventas
    ] + [
        {"fecha": c.fecha, "tipo": "cobro", "id": c.id,
         "comprobante": numeracion.formatear("R", c.numero), "debe": CERO, "haber": c.importe}
        for c in cobros
    ]  # fmt: skip
    movimientos.sort(key=lambda m: (m["fecha"], m["tipo"] != "venta", m["id"]))
    saldo = CERO
    for m in movimientos:
        saldo += m["debe"] - m["haber"]
        m["saldo"] = precision.dinero(saldo)
    return movimientos[-limite:]

"""Idempotencia de operaciones de escritura.

El cliente genera una clave única por intención de operación (header ``Idempotency-Key``,
p. ej. un UUID creado al abrir el formulario) y la reenvía en cada reintento.

- Misma clave + mismo payload + mismo usuario/endpoint -> se devuelve la respuesta
  original SIN volver a ejecutar la operación.
- Misma clave con otro payload (o de otro usuario/endpoint) -> 409.
- Dos pedidos simultáneos con la misma clave: el segundo espera al primero en el primer
  bloqueo que compartan (variantes, pedido, cliente o la clave misma) y después falla: por
  la clave repetida o por una regla de negocio que el primero acaba de cambiar (sin stock,
  pedido cerrado, venta ya anulada). Por eso, ante CUALQUIER error, se relee la clave en una
  transacción nueva: si el primero confirmó, se devuelve su respuesta y no el error.
- Si MySQL corta la conexión al confirmar, se consulta la clave para saber si quedó
  registrada; si no hay certeza se informa 503 y el reintento con la misma clave es seguro.

La operación de base y su clave se confirman juntas. Para correo, se confirma
primero la reserva y luego se despacha fuera de los reintentos de MySQL.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from flask import current_app
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.errors import AppError, ConflictoError, ServicioNoDisponibleError, ValidacionError
from app.models import Idempotencia
from app.services.salida_correo import Lote
from app.services.transacciones import REINTENTABLES, codigo_mysql, ejecutar_transaccion

log = logging.getLogger(__name__)

# MySQL cerró o perdió la conexión: no se sabe si la transacción llegó a confirmarse.
CONEXION_PERDIDA = frozenset({2003, 2006, 2013, 2055})

_PATRON_CLAVE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_-]{7,79}$")


@dataclass(frozen=True)
class ResultadoIdempotente:
    estado_http: int
    cuerpo: Any
    repetida: bool


@dataclass(frozen=True)
class Operacion:
    """Quién pide una venta o compra y cómo reconocerla si se reintenta."""

    usuario_id: int
    clave: str
    hash_payload: str


def validar_clave(clave: str | None) -> str:
    if not clave or not _PATRON_CLAVE.match(clave):
        raise ValidacionError(
            "Falta la clave de idempotencia o es inválida (8 a 80 caracteres: letras, "
            "dígitos, '-', '_' o ':'). Enviala en el header Idempotency-Key.",
            code="clave_idempotencia_invalida",
        )
    return clave


def _normalizar(valor: Any) -> Any:
    if isinstance(valor, Decimal):
        return format(valor.normalize(), "f")
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    raise TypeError(f"Tipo no serializable en payload: {type(valor).__name__}")


def hash_payload(payload: Any) -> str:
    """SHA-256 del JSON canónico: mismo resultado sin importar el orden de las claves."""
    canonico = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_normalizar
    )
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def _a_json(cuerpo: Any) -> Any:
    # Se guarda exactamente lo que verá el cliente (fechas/decimales ya serializados).
    return json.loads(current_app.json.dumps(cuerpo))


def _resolver_existente(
    existente: Idempotencia, *, usuario_id: int, endpoint: str, hash_: str
) -> ResultadoIdempotente:
    misma_operacion = existente.usuario_id == usuario_id and existente.endpoint == endpoint
    reserva_correo = existente.estado_http == 202 and bool(
        (existente.respuesta or {}).get("reserva_correo")
    )
    if not misma_operacion or existente.hash_payload != hash_:
        # Al mismo usuario se le informa qué quedó registrado: si perdió la respuesta y
        # editó los datos antes de reintentar, así puede recuperarlo sin duplicarlo.
        raise ConflictoError(
            "La clave de idempotencia ya se usó con otros datos. Generá una clave nueva.",
            code="clave_idempotencia_reutilizada",
            details=(
                {"registrada": existente.respuesta}
                if misma_operacion and not reserva_correo
                else None
            ),
        )
    if reserva_correo:
        raise ConflictoError(
            "Envío en curso o sin confirmación. Verificá la entrega antes de reenviar.",
            code="correo_pendiente",
        )
    return ResultadoIdempotente(existente.estado_http, existente.respuesta, repetida=True)


def _recuperar(
    exc: AppError | DBAPIError,
    clave: str,
    resolver: Callable[[Idempotencia], ResultadoIdempotente],
) -> ResultadoIdempotente:
    """La operación falló: si otra solicitud ya la registró con esta clave, su respuesta.

    Si no, se lanza el error original (o 503 si la base no permitió completar o confirmar).
    """

    def _buscar(session: Session) -> ResultadoIdempotente | None:
        existente = session.get(Idempotencia, clave, populate_existing=True)
        return None if existente is None else resolver(existente)

    try:
        guardada = ejecutar_transaccion(_buscar)
    except DBAPIError:
        log.exception("No se pudo consultar la clave de idempotencia tras un error")
        guardada = None
    if guardada is not None:
        return guardada
    if isinstance(exc, DBAPIError):
        codigo = codigo_mysql(exc)
        if exc.connection_invalidated or codigo in CONEXION_PERDIDA:
            log.error("Conexión con MySQL interrumpida (código %s)", codigo, exc_info=exc)
            raise ServicioNoDisponibleError(
                "Se interrumpió la conexión con la base de datos y no se pudo confirmar la "
                "operación. Reintentá sin cambiar los datos: si ya se registró, no se repite.",
                code="conexion_interrumpida",
            ) from exc
        if codigo in REINTENTABLES:
            log.error("Bloqueo de MySQL sin resolver tras los reintentos (código %s)", codigo)
            raise ServicioNoDisponibleError(
                "Otra operación está usando los mismos datos. No se registró nada: esperá "
                "unos segundos y reintentá.",
                code="datos_ocupados",
            ) from exc
    raise exc


def ejecutar_idempotente(
    *,
    clave: str | None,
    usuario_id: int,
    endpoint: str,
    payload: Any,
    operacion: Callable[[Session], tuple[int, Any]],
) -> ResultadoIdempotente:
    clave = validar_clave(clave)
    hash_ = hash_payload(payload)

    def resolver(existente: Idempotencia) -> ResultadoIdempotente:
        return _resolver_existente(existente, usuario_id=usuario_id, endpoint=endpoint, hash_=hash_)

    def _tx(session: Session) -> ResultadoIdempotente | Lote:
        existente = session.get(Idempotencia, clave, populate_existing=True)
        if existente is not None:
            return resolver(existente)
        estado_http, cuerpo = operacion(session)
        lote = cuerpo if isinstance(cuerpo, Lote) else None
        cuerpo = {"reserva_correo": True} if lote else _a_json(cuerpo)
        session.add(
            Idempotencia(
                clave=clave,
                usuario_id=usuario_id,
                endpoint=endpoint,
                hash_payload=hash_,
                estado_http=202 if lote else estado_http,
                respuesta=cuerpo,
            )
        )
        session.flush()  # si otra transacción registró la misma clave, falla acá
        return lote or ResultadoIdempotente(estado_http, cuerpo, repetida=False)

    try:
        resultado = ejecutar_transaccion(_tx)
    except (AppError, DBAPIError) as exc:
        return _recuperar(exc, clave, resolver)

    if not isinstance(resultado, Lote):
        return resultado

    # Solo el ganador llega aquí, ya fuera del commit y de sus reintentos.
    entregas = resultado.despachar()

    # Nadie recibió nada: se informa el error en lugar de una respuesta.
    error = resultado.error(entregas)

    def cerrar(session: Session) -> ResultadoIdempotente | None:
        reserva = session.get(Idempotencia, clave, with_for_update=True, populate_existing=True)
        if not reserva or reserva.estado_http != 202 or reserva.hash_payload != hash_:
            raise ConflictoError("No se pudo confirmar el envío. Verificá la entrega.")
        cuerpo = _a_json(resultado.finalizar(session, entregas))
        if error is not None and getattr(error, "incierto", False):
            return None  # la reserva queda: esta clave no vuelve a enviar
        # La cuenta de aplicación tiene INSERT y DELETE, no UPDATE en idempotencia.
        session.delete(reserva)
        session.flush()
        if error is not None:
            return None  # fallo confirmado: la misma clave puede reintentar
        session.add(
            Idempotencia(
                clave=clave,
                usuario_id=usuario_id,
                endpoint=endpoint,
                hash_payload=hash_,
                estado_http=200,
                respuesta=cuerpo,
            )
        )
        return ResultadoIdempotente(200, cuerpo, repetida=False)

    cierre = ejecutar_transaccion(cerrar)
    if error is not None:
        raise error
    return cierre

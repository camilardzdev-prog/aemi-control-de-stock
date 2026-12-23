"""Idempotencia de operaciones de escritura.

El cliente genera una clave única por intención de operación (header ``Idempotency-Key``,
p. ej. un UUID creado al abrir el formulario) y la reenvía en cada reintento.

- Misma clave + mismo payload + mismo usuario/endpoint -> se devuelve la respuesta
  original SIN volver a ejecutar la operación.
- Misma clave con otro payload (o de otro usuario/endpoint) -> 409.
- Dos pedidos simultáneos con la misma clave: el segundo espera al primero (bloqueo de
  la clave primaria en InnoDB), su transacción se revierte y devuelve la respuesta guardada.

La operación de base y su clave se confirman juntas. Para correo, se confirma
primero la reserva y luego se despacha fuera de los reintentos de MySQL.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from flask import current_app
from sqlalchemy.orm import Session

from app.errors import ConflictoError, ValidacionError
from app.models import Idempotencia
from app.services.salida_correo import Lote
from app.services.transacciones import ejecutar_transaccion

_PATRON_CLAVE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_-]{7,79}$")


@dataclass(frozen=True)
class ResultadoIdempotente:
    estado_http: int
    cuerpo: Any
    repetida: bool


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
    if (
        existente.usuario_id != usuario_id
        or existente.endpoint != endpoint
        or existente.hash_payload != hash_
    ):
        raise ConflictoError(
            "La clave de idempotencia ya se usó con otros datos. Generá una clave nueva.",
            code="clave_idempotencia_reutilizada",
        )
    if existente.estado_http == 202 and (existente.respuesta or {}).get("reserva_correo"):
        raise ConflictoError(
            "Envío en curso o sin confirmación. Verificá la entrega antes de reenviar.",
            code="correo_pendiente",
        )
    return ResultadoIdempotente(existente.estado_http, existente.respuesta, repetida=True)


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

    def _tx(session: Session) -> ResultadoIdempotente | Lote:
        existente = session.get(Idempotencia, clave, populate_existing=True)
        if existente is not None:
            return _resolver_existente(
                existente, usuario_id=usuario_id, endpoint=endpoint, hash_=hash_
            )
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
    except ConflictoError as exc:
        restriccion = (exc.details or {}).get("restriccion") if exc.code == "duplicado" else None
        if restriccion != "idempotencia.PRIMARY":
            raise
        resultado = ejecutar_transaccion(_tx)

    if not isinstance(resultado, Lote):
        return resultado

    # Solo el ganador llega aquí, ya fuera del commit y de sus reintentos.
    entregas = resultado.despachar()

    def cerrar(session: Session) -> ResultadoIdempotente:
        reserva = session.get(Idempotencia, clave, with_for_update=True, populate_existing=True)
        if not reserva or reserva.estado_http != 202 or reserva.hash_payload != hash_:
            raise ConflictoError("No se pudo confirmar el envío. Verificá la entrega.")
        cuerpo = _a_json(resultado.finalizar(session, entregas))
        # La cuenta de aplicación tiene INSERT y DELETE, no UPDATE en idempotencia.
        session.delete(reserva)
        session.flush()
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

    return ejecutar_transaccion(cerrar)

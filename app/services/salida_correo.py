"""Entrega de correos después del commit. Solo despacha quien confirmó la reserva.

Cada mensaje guarda su resultado apenas se conoce. **Fallido**: nadie lo recibió, se libera la
reserva y se puede reintentar. **Incierto**: puede haber llegado, la reserva queda y no se reenvía
solo. La reserva no guarda cuerpos ni direcciones.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.errors import AppError
from app.services import correo
from app.services.transacciones import ejecutar_transaccion

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lote:
    mensajes: list[correo.Mensaje]
    finalizar: Callable[[Session, list[correo.ResultadoEnvio]], dict]
    # Guarda el resultado del mensaje i apenas se despacha, en su propia transacción.
    registrar: Callable[[Session, int, correo.ResultadoEnvio], None] | None = None

    def __post_init__(self):
        for mensaje in self.mensajes:
            correo.construir(mensaje)  # validar antes de reservar

    def despachar(self) -> list[correo.ResultadoEnvio]:
        # Nunca llamar desde una operación que se pueda reintentar.
        resultados = []
        for indice, mensaje in enumerate(self.mensajes):
            resultado = _despachar_uno(mensaje)
            resultados.append(resultado)
            if self.registrar:
                try:
                    ejecutar_transaccion(lambda s, i=indice, r=resultado: self.registrar(s, i, r))
                except DBAPIError:
                    # Sin registro queda como reservado: se trata como incierto, no se repite.
                    log.exception("No se pudo guardar el resultado de un envío de correo")
        return resultados

    @staticmethod
    def error(resultados: list[correo.ResultadoEnvio]) -> AppError | None:
        """Error a informar si NINGÚN mensaje salió (si alguno salió, se informa el detalle)."""
        if any(r.error is None for r in resultados):
            return None
        inciertos = [r.error for r in resultados if r.estado == "incierto"]
        return (inciertos or [r.error for r in resultados] or [None])[0]


def _despachar_uno(mensaje: correo.Mensaje) -> correo.ResultadoEnvio:
    try:
        return correo.enviar(mensaje)
    except AppError as exc:
        error = exc
    except Exception:
        log.exception("Error inesperado al despachar un correo")
        error = correo.CorreoNoDisponibleError(
            correo.MSJ_INCIERTO, code="entrega_incierta", incierto=True
        )
    return correo.ResultadoEnvio.fallo(mensaje, error)


def ejecutar_consola(preparar: Callable[[Session], Lote | dict]) -> dict:
    lote = ejecutar_transaccion(preparar)
    if not isinstance(lote, Lote):
        return lote
    resultados = lote.despachar()
    cuerpo = ejecutar_transaccion(lambda s: lote.finalizar(s, resultados))
    if error := lote.error(resultados):
        raise error
    return cuerpo

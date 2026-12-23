"""Cola de entrega inmediata. Solo el dueño de la reserva confirmada despacha.

No conservar cuerpos ni direcciones en la reserva. Ante una caída después del
commit, dejar la intención para revisión en lugar de repetir un SMTP incierto.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.services import correo
from app.services.transacciones import ejecutar_transaccion


@dataclass(frozen=True)
class Lote:
    mensajes: list[correo.Mensaje]
    finalizar: Callable[[Session, list[correo.ResultadoEnvio]], dict]

    def __post_init__(self):
        for mensaje in self.mensajes:
            correo.construir(mensaje)  # validar antes de reservar

    def despachar(self) -> list[correo.ResultadoEnvio]:
        # Nunca llamar desde una operación que se pueda reintentar.
        return [correo.enviar(mensaje) for mensaje in self.mensajes]


def ejecutar_consola(preparar: Callable[[Session], Lote | dict]) -> dict:
    lote = ejecutar_transaccion(preparar)
    if not isinstance(lote, Lote):
        return lote
    resultados = lote.despachar()
    return ejecutar_transaccion(lambda s: lote.finalizar(s, resultados))

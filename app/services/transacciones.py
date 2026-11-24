"""Ejecución transaccional con reintento y traducción de errores de MySQL.

Toda operación que escribe en la base pasa por ``ejecutar_transaccion``:

    resultado = ejecutar_transaccion(lambda session: servicio.hacer_algo(session, ...))

Reglas:
- La operación recibe la sesión y NO hace commit ni rollback: lo hace esta función.
- Ante un deadlock (1213) o un lock wait timeout (1205), MySQL aborta la transacción
  (o la sentencia); se hace rollback y la operación COMPLETA se vuelve a ejecutar.
  Por eso la operación no debe tener efectos fuera de la base (archivos, emails, etc.).
- Los errores de integridad se traducen a errores de dominio (409/422) con un código
  estable; los demás se propagan y terminan como 500 genérico (detalle solo en el log).
"""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.errors import AppError, ConflictoError, ValidacionError
from app.extensions import db

log = logging.getLogger(__name__)

# Errores transitorios de concurrencia: se reintenta la transacción completa.
DEADLOCK = 1213
LOCK_WAIT_TIMEOUT = 1205
REINTENTABLES = frozenset({DEADLOCK, LOCK_WAIT_TIMEOUT})

INTENTOS_POR_DEFECTO = 3
ESPERA_BASE_S = 0.05

# Códigos de MySQL traducidos a errores de dominio
SIGNAL_TRIGGER = 1644
CHECK_VIOLADO = 3819
CLAVE_DUPLICADA = 1062
FK_PADRE_INEXISTENTE = 1452
FK_REGISTRO_EN_USO = 1451
DATO_DEMASIADO_LARGO = 1406
FUERA_DE_RANGO = 1264
VALOR_INVALIDO = frozenset({1265, 1292, 1366})

_PATRON_SIGNAL = re.compile(r"^([A-Z_]+):\s*(.+)$")
_PATRON_CHECK = re.compile(r"Check constraint '([^']+)' is violated")
_PATRON_DUPLICADO = re.compile(r"for key '([^']+)'")


def codigo_mysql(exc: BaseException) -> int | None:
    """Código numérico de MySQL de una excepción de SQLAlchemy/PyMySQL (o None)."""
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", None)
    if args and isinstance(args[0], int):
        return args[0]
    return None


def _mensaje_mysql(exc: BaseException) -> str:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return str(args[1]) if len(args) > 1 else ""


def traducir_error_db(exc: DBAPIError) -> AppError | None:
    """Convierte un error de MySQL en un error de dominio, o None si no corresponde."""
    codigo = codigo_mysql(exc)
    mensaje = _mensaje_mysql(exc)

    if codigo == SIGNAL_TRIGGER:
        m = _PATRON_SIGNAL.match(mensaje)
        if m:
            detalle = m.group(2)
            return ConflictoError(detalle[:1].upper() + detalle[1:], code=m.group(1).lower())
        return ConflictoError(
            "La operación viola una regla de integridad.", code="regla_integridad"
        )
    if codigo == CHECK_VIOLADO:
        m = _PATRON_CHECK.search(mensaje)
        return ValidacionError(
            "Los datos no cumplen una restricción del sistema.",
            code="restriccion_violada",
            details={"restriccion": m.group(1) if m else None},
        )
    if codigo == CLAVE_DUPLICADA:
        m = _PATRON_DUPLICADO.search(mensaje)
        # No se devuelve el valor duplicado, solo qué restricción se violó.
        return ConflictoError(
            "Ya existe un registro con esos datos.",
            code="duplicado",
            details={"restriccion": m.group(1) if m else None},
        )
    if codigo == FK_PADRE_INEXISTENTE:
        return ValidacionError(
            "Se hace referencia a un registro que no existe.", code="referencia_inexistente"
        )
    if codigo == FK_REGISTRO_EN_USO:
        return ConflictoError(
            "El registro está en uso y no puede eliminarse.", code="registro_en_uso"
        )
    if codigo == FUERA_DE_RANGO:
        return ValidacionError(
            "Un valor numérico está fuera del rango admitido.", code="valor_fuera_de_rango"
        )
    if codigo == DATO_DEMASIADO_LARGO:
        return ValidacionError(
            "Un valor supera el largo máximo permitido.", code="valor_demasiado_largo"
        )
    if codigo in VALOR_INVALIDO:
        return ValidacionError("Un valor tiene un formato inválido.", code="valor_invalido")
    return None


def _espera(intento: int) -> float:
    # Backoff exponencial con jitter (evita que dos transacciones choquen de nuevo).
    return ESPERA_BASE_S * (2 ** (intento - 1)) + secrets.randbelow(50) / 1000


def ejecutar_transaccion[T](
    operacion: Callable[[Session], T],
    *,
    intentos: int = INTENTOS_POR_DEFECTO,
    dormir: Callable[[float], None] = time.sleep,
) -> T:
    """Ejecuta ``operacion(session)`` en una transacción; commit o rollback + reintento."""
    session = db.session
    if session.new or session.dirty or session.deleted:
        raise RuntimeError("Hay cambios pendientes fuera de una transacción controlada.")

    for intento in range(1, intentos + 1):
        try:
            resultado = operacion(session)
            session.commit()
            return resultado
        except DBAPIError as exc:
            session.rollback()
            codigo = codigo_mysql(exc)
            if codigo in REINTENTABLES and intento < intentos:
                espera = _espera(intento)
                log.warning(
                    "Transacción abortada por concurrencia (MySQL %s); reintento %s/%s en %.3fs",
                    codigo,
                    intento + 1,
                    intentos,
                    espera,
                )
                dormir(espera)
                continue
            traducido = traducir_error_db(exc)
            if traducido is not None:
                raise traducido from exc
            raise
        except BaseException:
            session.rollback()
            raise
    raise AssertionError("inalcanzable")  # pragma: no cover

"""Numeración correlativa sin huecos (ventas, compras).

El número se toma con ``SELECT ... FOR UPDATE`` sobre ``secuencias`` dentro de la misma
transacción que crea el comprobante: si la operación falla, el rollback libera el número
y el siguiente comprobante lo reutiliza. Así no quedan huecos ni duplicados.

Orden de bloqueos: se pide el número DESPUÉS de bloquear las variantes y nunca se piden
variantes después de tener la secuencia; ese orden fijo evita deadlocks.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Secuencia


def siguiente_numero(session: Session, nombre: str) -> int:
    secuencia = session.execute(
        select(Secuencia)
        .where(Secuencia.nombre == nombre)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    secuencia.ultimo_valor += 1
    session.flush()
    return secuencia.ultimo_valor


def formatear(prefijo: str, numero: int) -> str:
    return f"{prefijo}-{numero:08d}"

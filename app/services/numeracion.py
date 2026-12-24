"""Numeración correlativa sin huecos ni duplicados.

El número se toma con ``FOR UPDATE`` en la misma transacción que crea el comprobante: si falla, el
rollback lo libera. Se pide después de bloquear las variantes: ese orden fijo evita deadlocks.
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

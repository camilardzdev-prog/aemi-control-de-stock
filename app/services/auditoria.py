"""Registro de acciones administrativas en la tabla inmutable ``auditoria``.

``registrar`` agrega la fila a la sesión de la operación en curso: se confirma o se
descarta junto con ella (nunca queda una auditoría de algo que no ocurrió).
"""

from __future__ import annotations

import ipaddress
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from flask import g, has_request_context, request
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import Auditoria, Usuario
from app.security.contexto import usuario_actual_id
from app.services.filtros import Periodo, patron_like

_ACCION = re.compile(r"^[a-z][a-z_]*\.[a-z][a-z_]*$")
_CLAVE_SENSIBLE = re.compile(r"pass|contras|hash|token|secret|csrf|cookie|api_?key", re.I)
MASCARA = "***"


def sanear(valor: Any) -> Any:
    """Copia serializable a JSON sin datos sensibles (contraseñas, hashes, tokens)."""
    if isinstance(valor, dict):
        return {
            str(k): (MASCARA if _CLAVE_SENSIBLE.search(str(k)) else sanear(v))
            for k, v in valor.items()
        }
    if isinstance(valor, (list, tuple, set)):
        return [sanear(v) for v in valor]
    if isinstance(valor, Decimal):
        return format(valor, "f")
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, bytes):
        return None
    return valor


def _ip_binaria() -> bytes | None:
    if not has_request_context() or not request.remote_addr:
        return None
    try:
        return ipaddress.ip_address(request.remote_addr).packed
    except ValueError:
        return None


def registrar(
    session: Session,
    accion: str,
    entidad: str,
    entidad_id: int | None = None,
    *,
    antes: dict | None = None,
    despues: dict | None = None,
    usuario_id: int | None = None,
) -> Auditoria:
    if not _ACCION.match(accion):
        raise ValueError(f"Acción de auditoría inválida: {accion!r} (formato entidad.verbo)")
    if usuario_id is None:
        usuario_id = usuario_actual_id(obligatorio=False)
    registro = Auditoria(
        usuario_id=usuario_id,
        accion=accion,
        entidad=entidad,
        entidad_id=entidad_id,
        datos_antes=sanear(antes) if antes is not None else None,
        datos_despues=sanear(despues) if despues is not None else None,
        ip=_ip_binaria(),
        user_agent=(request.user_agent.string[:255] or None) if has_request_context() else None,
        request_id=g.get("request_id") if has_request_context() else None,
    )
    session.add(registro)
    return registro


def consulta(
    *,
    accion: str,
    entidad: str,
    usuario_id: int | None,
    entidad_id: int | None,
    periodo: Periodo,
) -> Select[Any]:
    """Registros con el nombre de quien hizo cada acción, del más nuevo al más viejo."""
    registros = select(Auditoria, Usuario.nombre).outerjoin(
        Usuario, Usuario.id == Auditoria.usuario_id
    )
    if accion:
        patron = patron_like(accion, prefijo=True)
        registros = registros.where(Auditoria.accion.like(patron, escape="\\"))
    if entidad:
        registros = registros.where(Auditoria.entidad == entidad)
    if usuario_id is not None:
        registros = registros.where(Auditoria.usuario_id == usuario_id)
    if entidad_id is not None:
        registros = registros.where(Auditoria.entidad_id == entidad_id)
    return periodo.filtrar(registros, Auditoria.fecha).order_by(Auditoria.id.desc())

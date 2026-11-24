"""Decoradores para vistas de la API."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import jsonify, request
from sqlalchemy.orm import Session

from app.errors import ValidacionError
from app.security.contexto import usuario_actual_id
from app.services.idempotencia import ejecutar_idempotente

HEADER_CLAVE = "Idempotency-Key"
HEADER_REPETIDA = "Idempotent-Replayed"


def idempotente(endpoint: str, *, excluir_del_hash: tuple[str, ...] = ()):
    """Vista de escritura idempotente.

    La vista decorada recibe ``(payload, session, **kwargs_de_ruta)`` y devuelve
    ``(estado_http, data)``. No hace commit: lo hace la transacción idempotente.

    ``excluir_del_hash``: campos que NO se incluyen en el hash guardado (p. ej. contraseñas:
    un SHA-256 de una contraseña no debe quedar almacenado en ninguna tabla).
    """

    def decorador(vista: Callable[..., tuple[int, Any]]):
        @wraps(vista)
        def envoltura(**kwargs):
            usuario_id = usuario_actual_id()
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                raise ValidacionError("El cuerpo debe ser un objeto JSON.", code="json_invalido")

            def operacion(session: Session) -> tuple[int, Any]:
                return vista(payload, session, **kwargs)

            resultado = ejecutar_idempotente(
                clave=request.headers.get(HEADER_CLAVE),
                usuario_id=usuario_id,
                endpoint=endpoint,
                # Los parámetros de la ruta forman parte de la intención (p. ej. el id editado).
                payload={
                    "ruta": kwargs,
                    "cuerpo": {k: v for k, v in payload.items() if k not in excluir_del_hash},
                },
                operacion=operacion,
            )
            respuesta = jsonify({"data": resultado.cuerpo})
            respuesta.status_code = resultado.estado_http
            if resultado.repetida:
                respuesta.headers[HEADER_REPETIDA] = "true"
            return respuesta

        return envoltura

    return decorador

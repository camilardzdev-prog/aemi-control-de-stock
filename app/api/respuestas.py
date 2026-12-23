"""Convención de respuestas de la API.

Éxito, un recurso:     {"data": {...}}
Éxito, una lista:      {"data": [...], "meta": {"pagina", "por_pagina", "total", "paginas"}}
Error (app/errors.py): {"error": {"code", "message", "details"?, "request_id"}}

Parámetros de listado:
    ?pagina=1&por_pagina=25&orden=-fecha,nombre
``orden`` solo acepta campos de una lista blanca (nunca se interpola texto del cliente en SQL).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from flask import jsonify, request
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.errors import ValidacionError

POR_PAGINA_DEFECTO = 25
POR_PAGINA_MAXIMO = 100


@dataclass(frozen=True)
class Paginacion:
    pagina: int
    por_pagina: int

    @property
    def offset(self) -> int:
        return (self.pagina - 1) * self.por_pagina


def _entero(nombre: str, defecto: int, minimo: int, maximo: int, errores: dict) -> int:
    crudo = request.args.get(nombre)
    if crudo is None or crudo == "":
        return defecto
    try:
        valor = int(crudo)
    except ValueError:
        errores[nombre] = "Debe ser un número entero."
        return defecto
    if not minimo <= valor <= maximo:
        errores[nombre] = f"Debe estar entre {minimo} y {maximo}."
    return valor


def parametros_paginacion() -> Paginacion:
    errores: dict[str, str] = {}
    pagina = _entero("pagina", 1, 1, 1_000_000, errores)
    por_pagina = _entero("por_pagina", POR_PAGINA_DEFECTO, 1, POR_PAGINA_MAXIMO, errores)
    if errores:
        raise ValidacionError("Parámetros de paginación inválidos.", details={"campos": errores})
    return Paginacion(pagina, por_pagina)


def parametro_orden(permitidos: Mapping[str, Any], defecto: str) -> list:
    """Traduce ``orden=-fecha,nombre`` a cláusulas ORDER BY usando solo columnas permitidas."""
    crudo = request.args.get("orden") or defecto
    clausulas = []
    for parte in crudo.split(","):
        parte = parte.strip()
        descendente = parte.startswith("-")
        campo = parte.lstrip("-")
        if campo not in permitidos:
            raise ValidacionError(
                "Campo de orden no permitido.",
                details={"campos": {"orden": f"Valores válidos: {', '.join(sorted(permitidos))}"}},
            )
        columna = permitidos[campo]
        clausulas.append(columna.desc() if descendente else columna.asc())
    return clausulas


def ok(data: Any, status: int = 200, headers: dict | None = None):
    return jsonify({"data": data}), status, headers or {}


def creado(data: Any, ubicacion: str | None = None):
    return ok(data, 201, {"Location": ubicacion} if ubicacion else None)


def paginado(
    session: Session,
    consulta: Select,
    paginacion: Paginacion,
    serializar: Callable[[Any], Any],
    *,
    escalares: bool = True,
    por_lote: bool = False,
):
    """Página de ``consulta``. Con ``por_lote``, ``serializar`` recibe la página entera."""
    total = session.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))
    pagina = consulta.limit(paginacion.por_pagina).offset(paginacion.offset)
    filas = session.scalars(pagina).all() if escalares else session.execute(pagina).all()
    meta = {
        "pagina": paginacion.pagina,
        "por_pagina": paginacion.por_pagina,
        "total": total,
        "paginas": math.ceil(total / paginacion.por_pagina) if total else 0,
    }
    datos = serializar(list(filas)) if por_lote else [serializar(f) for f in filas]
    return jsonify({"data": datos, "meta": meta}), 200

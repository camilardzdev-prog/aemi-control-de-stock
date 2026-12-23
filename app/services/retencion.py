"""Retención configurable por instalación.

Qué se depura (según los días configurados en ``configuracion`` → clave ``retencion``):
- claves de idempotencia ya usadas (tabla ``idempotencia``);
- correos guardados en modo "archivo" (``instance/correos/*.eml``);
- logs rotados (``instance/logs/app.log.N``).

Qué NO se depura nunca: movimientos de stock, ventas, compras y auditoría. Son el
historial que garantiza la integridad (stock = suma de movimientos) y están protegidos
por triggers. Para archivarlos se exportan (Excel/CSV); no se borran.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.errors import ValidacionError
from app.models import Configuracion, Idempotencia
from app.services import auditoria
from app.tiempo import ahora_utc

CLAVE = "retencion"
POR_DEFECTO = {"idempotencia_dias": 30, "correos_archivo_dias": 30, "logs_dias": 90}
LIMITES = {
    "idempotencia_dias": (1, 3650),
    "correos_archivo_dias": (1, 3650),
    "logs_dias": (7, 3650),
}


def obtener(session: Session) -> dict:
    registro = session.get(Configuracion, CLAVE)
    return {**POR_DEFECTO, **(registro.valor if registro else {})}


def guardar(session: Session, datos: dict, *, actor_id: int) -> dict:
    nuevo = obtener(session)
    errores = {}
    for clave, (minimo, maximo) in LIMITES.items():
        if clave in datos:
            valor = datos[clave]
            if (
                isinstance(valor, bool)
                or not isinstance(valor, int)
                or not minimo <= valor <= maximo
            ):
                errores[clave] = [f"Entero entre {minimo} y {maximo}."]
            else:
                nuevo[clave] = valor
    desconocidas = set(datos) - set(LIMITES)
    if desconocidas:
        errores["campos"] = [f"No permitidos: {', '.join(sorted(desconocidas))}"]
    if errores:
        raise ValidacionError(details={"campos": errores})
    registro = session.get(Configuracion, CLAVE, with_for_update=True)
    antes = dict(registro.valor) if registro else None
    if registro is None:
        session.add(Configuracion(clave=CLAVE, valor=nuevo, actualizado_por=actor_id))
    else:
        registro.valor = nuevo
        registro.actualizado_por = actor_id
    auditoria.registrar(
        session,
        "retencion.configurar",
        "configuracion",
        antes=antes,
        despues=nuevo,
        usuario_id=actor_id,
    )
    return nuevo


def _archivos_viejos(carpeta: Path, patron: str, dias: int) -> list[Path]:
    if not carpeta.is_dir():
        return []
    limite = datetime.now().timestamp() - dias * 86400
    return [p for p in carpeta.glob(patron) if p.is_file() and p.stat().st_mtime < limite]


def depurar(session: Session, *, simular: bool = False) -> dict:
    config = obtener(session)
    corte = ahora_utc() - timedelta(days=config["idempotencia_dias"])
    claves = session.scalar(
        select(func.count()).select_from(Idempotencia).where(Idempotencia.creado_en < corte)
    )
    instancia = Path(current_app.instance_path)
    correos = _archivos_viejos(instancia / "correos", "*.eml", config["correos_archivo_dias"])
    logs = _archivos_viejos(instancia / "logs", "app.log.*", config["logs_dias"])
    resultado = {
        "simulacion": simular,
        "claves_idempotencia": int(claves or 0),
        "correos_archivo": len(correos),
        "logs_rotados": len(logs),
        "configuracion": config,
    }
    if simular:
        return resultado
    session.execute(delete(Idempotencia).where(Idempotencia.creado_en < corte))
    for archivo in correos + logs:
        archivo.unlink(missing_ok=True)
    auditoria.registrar(session, "retencion.depurar", "sistema", despues=resultado)
    return resultado

"""Edición controlada de los datos del negocio y de la moneda (tabla ``configuracion``).

- Solo con ``configuracion.administrar``; cada cambio queda en la auditoría con los
  valores de antes y de después.
- Cambiar la moneda cambia cómo se MUESTRAN los importes (código y símbolo). Los
  importes guardados no se convierten: el sistema no hace cambio de divisas.
- Se validan con las mismas reglas que la instalación (``services/instalacion.py``).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.errors import ValidacionError
from app.models import Configuracion
from app.services import auditoria
from app.validacion import moneda_valida, normalizar_cuit

MONEDA_POR_DEFECTO = {
    "codigo": "ARS",
    "simbolo": "$",
    "decimales": 2,
    "separador_miles": ".",
    "separador_decimal": ",",
}


def _valor(session: Session, clave: str, defecto: dict) -> dict:
    registro = session.get(Configuracion, clave)
    return {**defecto, **((registro.valor or {}) if registro else {})}


def obtener(session: Session) -> dict:
    return {
        "negocio": _valor(session, "negocio", {"nombre": None, "cuit": None}),
        "moneda": _valor(session, "moneda", MONEDA_POR_DEFECTO),
    }


def _guardar(session: Session, clave: str, nuevo: dict, *, actor_id: int) -> dict:
    registro = session.get(Configuracion, clave, with_for_update=True)
    antes = dict(registro.valor) if registro else None
    if antes == nuevo:
        return nuevo  # sin cambios: nada que auditar
    if registro is None:
        session.add(Configuracion(clave=clave, valor=nuevo, actualizado_por=actor_id))
    else:
        registro.valor = nuevo
        registro.actualizado_por = actor_id
    auditoria.registrar(
        session,
        f"configuracion.{clave}",
        "configuracion",
        antes=antes,
        despues=nuevo,
        usuario_id=actor_id,
    )
    return nuevo


def actualizar_negocio(session: Session, datos: dict, *, actor_id: int) -> dict:
    errores: dict[str, list[str]] = {}
    nombre = (datos.get("nombre") or "").strip()
    if not 1 <= len(nombre) <= 160:
        errores["nombre"] = ["Obligatorio, hasta 160 caracteres."]
    cuit = (datos.get("cuit") or "").strip()
    if cuit:
        normalizado = normalizar_cuit(cuit)
        if normalizado is None:
            errores["cuit"] = ["CUIT inválido (11 dígitos con dígito verificador correcto)."]
        cuit = normalizado
    if errores:
        raise ValidacionError(details={"campos": errores})
    actual = _valor(session, "negocio", {})
    return _guardar(
        session, "negocio", {**actual, "nombre": nombre, "cuit": cuit or None}, actor_id=actor_id
    )


def actualizar_moneda(session: Session, datos: dict, *, actor_id: int) -> dict:
    errores: dict[str, list[str]] = {}
    codigo = (datos.get("codigo") or "").strip().upper()
    if not moneda_valida(codigo):
        errores["codigo"] = ["Código ISO 4217 de 3 letras (por ejemplo ARS)."]
    simbolo = (datos.get("simbolo") or "").strip()
    if not 1 <= len(simbolo) <= 5:
        errores["simbolo"] = ["Entre 1 y 5 caracteres."]
    if errores:
        raise ValidacionError(details={"campos": errores})
    actual = _valor(session, "moneda", MONEDA_POR_DEFECTO)
    return _guardar(
        session, "moneda", {**actual, "codigo": codigo, "simbolo": simbolo}, actor_id=actor_id
    )

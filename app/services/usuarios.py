"""Autenticación y administración de usuarios.

- Mensaje de error de login idéntico para email inexistente, contraseña incorrecta y
  usuario inactivo (no revela qué cuentas existen) y tiempo de respuesta similar
  (se verifica contra un hash ficticio cuando el email no existe).
- Bloqueo temporal tras LOGIN_MAX_INTENTOS fallidos (persistente en la base).
- Toda modificación que afecte el acceso (contraseña, rol, desactivación, cierre de
  sesión) incrementa ``version_sesion`` y revoca las sesiones existentes.
- Nunca puede quedar el sistema sin un administrador activo.
"""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from typing import Any

from flask import current_app
from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.errors import (
    AppError,
    ConflictoError,
    NoAutenticadoError,
    NoEncontradoError,
    ValidacionError,
)
from app.extensions import db
from app.models import Usuario
from app.security import passwords
from app.security.permisos import permisos_de
from app.services import auditoria
from app.services.transacciones import ejecutar_transaccion
from app.tiempo import ahora_utc
from app.validacion import normalizar_email


class CredencialesInvalidasError(NoAutenticadoError):
    code = "credenciales_invalidas"
    message = "Email o contraseña incorrectos."


class DemasiadosIntentosError(AppError):
    status = 429
    code = "demasiados_intentos"
    message = "Demasiados intentos fallidos. Esperá unos minutos y volvé a intentar."


@lru_cache(maxsize=1)
def _hash_ficticio() -> str:
    return passwords.hashear("contraseña-ficticia-para-igualar-tiempos")


def serializar(usuario: Usuario) -> dict:
    """Representación pública: nunca incluye hash, intentos ni versión de sesión."""
    return {
        "id": usuario.id,
        "nombre": usuario.nombre,
        "email": usuario.email,
        "rol": usuario.rol,
        "activo": bool(usuario.activo),
        "ultimo_login": usuario.ultimo_login,
        "creado_en": usuario.creado_en,
    }


def serializar_sesion(usuario: Usuario) -> dict:
    return {**serializar(usuario), "permisos": sorted(permisos_de(usuario.rol))}


def _validar_password(password: str, *, email: str, nombre: str, campo: str = "password") -> None:
    problemas = passwords.problemas_politica(password, email=email, nombre=nombre)
    if problemas:
        raise ValidacionError(
            "La contraseña no cumple la política.", details={"campos": {campo: problemas}}
        )


def _bloquear_para_actualizar(session: Session, usuario_id: int) -> Usuario:
    usuario = session.get(Usuario, usuario_id, with_for_update=True, populate_existing=True)
    if usuario is None:
        raise NoEncontradoError("El usuario no existe.")
    return usuario


# ------------------------------------------------------------------ autenticación
def autenticar(email: str, password: str, *, dispositivo_conocido: bool = False) -> Usuario:
    """Comprueba la contraseña y registra el resultado.

    Un dispositivo conocido no suma al bloqueo de la cuenta, no lo padece ni lo levanta: la API
    le lleva su propio contador (ver security/dispositivos).
    """
    cfg = current_app.config
    email_normalizado = normalizar_email(email) or ""
    usuario = db.session.scalar(select(Usuario).where(Usuario.email == email_normalizado))
    db.session.rollback()  # cierra la lectura; las escrituras van en transacciones propias

    if usuario is None:
        passwords.verificar(_hash_ficticio(), password)  # tiempo similar al caso real
        ejecutar_transaccion(
            lambda s: auditoria.registrar(
                s, "sesion.login_fallido", "usuario", despues={"email": email_normalizado}
            )
        )
        raise CredencialesInvalidasError()

    bloqueada = usuario.bloqueado_hasta and usuario.bloqueado_hasta > ahora_utc()
    if bloqueada and not dispositivo_conocido:
        raise DemasiadosIntentosError()

    # Se verifica siempre: saltearlo en una cuenta desactivada la delataría por el tiempo.
    if not passwords.verificar(usuario.password_hash, password) or not usuario.activo:

        def _registrar_fallo(session: Session) -> None:
            u = _bloquear_para_actualizar(session, usuario.id)
            if not dispositivo_conocido:
                u.intentos_fallidos += 1
            bloqueada = u.intentos_fallidos >= cfg["LOGIN_MAX_INTENTOS"]
            if bloqueada:
                u.bloqueado_hasta = ahora_utc() + timedelta(minutes=cfg["LOGIN_BLOQUEO_MINUTOS"])
                u.intentos_fallidos = 0
            auditoria.registrar(
                session,
                "sesion.bloqueo_temporal" if bloqueada else "sesion.login_fallido",
                "usuario",
                u.id,
                despues={"email": u.email},
            )

        ejecutar_transaccion(_registrar_fallo)
        raise CredencialesInvalidasError()

    def _registrar_exito(session: Session) -> Usuario:
        u = _bloquear_para_actualizar(session, usuario.id)
        if not dispositivo_conocido:
            u.intentos_fallidos = 0
            u.bloqueado_hasta = None
        u.ultimo_login = ahora_utc()
        if passwords.necesita_rehash(u.password_hash):
            u.password_hash = passwords.hashear(password)
        auditoria.registrar(session, "sesion.iniciar", "usuario", u.id, usuario_id=u.id)
        return u

    return ejecutar_transaccion(_registrar_exito)


def cerrar_sesiones(usuario_id: int) -> None:
    """Revoca todas las sesiones del usuario (cierre de sesión en todos los dispositivos)."""

    def _tx(session: Session) -> None:
        u = _bloquear_para_actualizar(session, usuario_id)
        u.version_sesion += 1
        auditoria.registrar(session, "sesion.cerrar", "usuario", u.id, usuario_id=u.id)

    ejecutar_transaccion(_tx)


def cambiar_password_propia(usuario_id: int, actual: str, nueva: str) -> Usuario:
    def _tx(session: Session) -> Usuario:
        u = _bloquear_para_actualizar(session, usuario_id)
        if not passwords.verificar(u.password_hash, actual):
            raise ValidacionError(
                "La contraseña actual no es correcta.",
                details={"campos": {"actual": ["La contraseña actual no es correcta."]}},
            )
        if actual == nueva:
            raise ValidacionError(
                "La contraseña nueva debe ser distinta.",
                details={"campos": {"nueva": ["Debe ser distinta de la actual."]}},
            )
        _validar_password(nueva, email=u.email, nombre=u.nombre, campo="nueva")
        u.password_hash = passwords.hashear(nueva)
        u.version_sesion += 1
        auditoria.registrar(session, "usuario.cambiar_password", "usuario", u.id, usuario_id=u.id)
        return u

    return ejecutar_transaccion(_tx)


# ------------------------------------------------------------------ administración
ORDEN = {
    "nombre": Usuario.nombre,
    "email": Usuario.email,
    "rol": Usuario.rol,
    "creado_en": Usuario.creado_en,
    "ultimo_login": Usuario.ultimo_login,
}


def consulta(
    texto: str, rol: str | None, activo: bool | None, *, orden: list[ColumnElement[Any]]
) -> Select[Any]:
    usuarios = select(Usuario)
    if texto:
        patron = f"%{texto}%"
        usuarios = usuarios.where(or_(Usuario.nombre.like(patron), Usuario.email.like(patron)))
    if rol:
        usuarios = usuarios.where(Usuario.rol == rol)
    if activo is not None:
        usuarios = usuarios.where(Usuario.activo.is_(activo))
    return usuarios.order_by(*orden, Usuario.id)


def crear(session: Session, datos: dict, *, actor_id: int) -> Usuario:
    email = normalizar_email(datos["email"])
    if email is None:
        raise ValidacionError(details={"campos": {"email": ["Email inválido."]}})
    nombre = datos["nombre"].strip()
    _validar_password(datos["password"], email=email, nombre=nombre)
    if session.scalar(select(func.count()).select_from(Usuario).where(Usuario.email == email)):
        raise ConflictoError("Ya existe un usuario con ese email.", code="email_en_uso")
    usuario = Usuario(
        nombre=nombre,
        email=email,
        rol=datos["rol"],
        password_hash=passwords.hashear(datos["password"]),
    )
    session.add(usuario)
    session.flush()
    session.refresh(usuario)
    auditoria.registrar(
        session,
        "usuario.crear",
        "usuario",
        usuario.id,
        despues=serializar(usuario),
        usuario_id=actor_id,
    )
    return usuario


def _admins_activos_excepto(session: Session, usuario_id: int) -> int:
    # FOR UPDATE: dos administradores no pueden desactivarse mutuamente a la vez.
    filas = session.execute(
        select(Usuario.id)
        .where(Usuario.rol == "admin", Usuario.activo.is_(True), Usuario.id != usuario_id)
        .with_for_update()
    ).all()
    return len(filas)


def actualizar(session: Session, usuario_id: int, cambios: dict, *, actor_id: int) -> Usuario:
    u = _bloquear_para_actualizar(session, usuario_id)
    antes = serializar(u)

    nuevo_rol = cambios.get("rol", u.rol)
    nuevo_activo = cambios.get("activo", bool(u.activo))
    pierde_admin = u.rol == "admin" and u.activo and (nuevo_rol != "admin" or not nuevo_activo)

    if pierde_admin and u.id == actor_id:
        raise ConflictoError(
            "No podés quitarte el rol de administrador ni desactivar tu propia cuenta.",
            code="auto_degradacion",
        )
    if pierde_admin and _admins_activos_excepto(session, u.id) == 0:
        raise ConflictoError(
            "Debe quedar al menos un administrador activo.", code="ultimo_administrador"
        )

    if "nombre" in cambios:
        u.nombre = cambios["nombre"].strip()
    afecta_acceso = nuevo_rol != u.rol or nuevo_activo != bool(u.activo)
    u.rol = nuevo_rol
    u.activo = nuevo_activo
    if afecta_acceso:
        u.version_sesion += 1  # el cambio rige de inmediato: se cierran sus sesiones
    session.flush()
    session.refresh(u)
    auditoria.registrar(
        session,
        "usuario.actualizar",
        "usuario",
        u.id,
        antes=antes,
        despues=serializar(u),
        usuario_id=actor_id,
    )
    return u


def restablecer_password(
    session: Session, usuario_id: int, password: str, *, actor_id: int
) -> Usuario:
    u = _bloquear_para_actualizar(session, usuario_id)
    _validar_password(password, email=u.email, nombre=u.nombre)
    u.password_hash = passwords.hashear(password)
    u.version_sesion += 1
    u.intentos_fallidos = 0
    u.bloqueado_hasta = None
    auditoria.registrar(
        session, "usuario.restablecer_password", "usuario", u.id, usuario_id=actor_id
    )
    return u

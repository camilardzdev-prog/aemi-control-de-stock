"""Instalación limpia de una instancia: configuración del negocio + primer administrador.

No crea productos, categorías, proveedores, ventas ni ningún dato de ejemplo.
Se niega a ejecutarse si el sistema ya fue instalado (no sobrescribe nada).
"""

from __future__ import annotations

from dataclasses import dataclass

from marshmallow import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.errors import ConflictoError, ValidacionError
from app.models import Configuracion, Usuario
from app.schemas import Dinero
from app.security import passwords
from app.services import auditoria, politicas
from app.tiempo import ahora_utc
from app.validacion import moneda_valida, normalizar_cuit, normalizar_email, zona_horaria_valida

CLAVES_CONFIGURACION = ("negocio", "moneda", "regional", "instalacion")


@dataclass
class DatosInstalacion:
    negocio_nombre: str
    admin_nombre: str
    admin_email: str
    admin_password: str
    zona_horaria: str
    negocio_cuit: str = ""
    moneda_codigo: str = "ARS"
    moneda_simbolo: str = "$"
    descuento_maximo: str = ""  # vacío: se define después en Configuración


def _porcentaje(texto: str) -> str:
    """ "12,5 %" -> "12.50"; vacío si no se definió. Lanza ValidationError."""
    limpio = texto.strip().removesuffix("%").strip()
    if not limpio:
        return ""
    valor = Dinero().deserialize(limpio)
    if valor > 100:
        raise ValidationError("Más de 100.")
    return format(valor, "f")


def validar(datos: DatosInstalacion) -> DatosInstalacion:
    """Normaliza y valida. Lanza ValidacionError con el detalle por campo."""
    errores: dict[str, str | list[str]] = {}

    datos.negocio_nombre = datos.negocio_nombre.strip()
    if not 1 <= len(datos.negocio_nombre) <= 160:
        errores["negocio_nombre"] = "Obligatorio, hasta 160 caracteres."

    if datos.negocio_cuit.strip():
        cuit = normalizar_cuit(datos.negocio_cuit)
        if cuit is None:
            errores["negocio_cuit"] = "CUIT inválido (11 dígitos con dígito verificador correcto)."
        else:
            datos.negocio_cuit = cuit
    else:
        datos.negocio_cuit = ""

    datos.moneda_codigo = datos.moneda_codigo.strip().upper()
    if not moneda_valida(datos.moneda_codigo):
        errores["moneda_codigo"] = "Código ISO 4217 de 3 letras (por ejemplo ARS)."
    datos.moneda_simbolo = datos.moneda_simbolo.strip()
    if not 1 <= len(datos.moneda_simbolo) <= 5:
        errores["moneda_simbolo"] = "Entre 1 y 5 caracteres."

    if not zona_horaria_valida(datos.zona_horaria):
        errores["zona_horaria"] = (
            "Zona horaria IANA inválida (por ejemplo America/Argentina/Buenos_Aires)."
        )

    try:
        datos.descuento_maximo = _porcentaje(datos.descuento_maximo)
    except ValidationError:
        errores["descuento_maximo"] = (
            "Un porcentaje entre 0 y 100 (por ejemplo 10), o vacío para definirlo después."
        )

    datos.admin_nombre = datos.admin_nombre.strip()
    if not 1 <= len(datos.admin_nombre) <= 120:
        errores["admin_nombre"] = "Obligatorio, hasta 120 caracteres."

    email = normalizar_email(datos.admin_email)
    if email is None:
        errores["admin_email"] = "Email inválido."
    else:
        datos.admin_email = email

    problemas = passwords.problemas_politica(
        datos.admin_password, email=datos.admin_email, nombre=datos.admin_nombre
    )
    if problemas:
        errores["admin_password"] = problemas

    if errores:
        raise ValidacionError("Datos de instalación inválidos.", details={"campos": errores})
    return datos


def ya_instalado(session: Session) -> bool:
    usuarios = session.scalar(select(func.count()).select_from(Usuario))
    configurado = session.scalar(
        select(func.count())
        .select_from(Configuracion)
        .where(Configuracion.clave.in_(CLAVES_CONFIGURACION))
    )
    return bool(usuarios or configurado)


def permisos_de_escritura_faltantes(engine: Engine) -> list[str]:
    """Comprueba que el usuario de la app tenga INSERT en las tablas que usa la instalación.

    Detecta si falta ejecutar sql/grants_app.sql.template, sin interpretar SHOW GRANTS.
    Usa ``INSERT ... SELECT ... WHERE 1 = 0``: MySQL valida el privilegio INSERT pero no
    inserta filas ni consume valores AUTO_INCREMENT (el primer admin queda con id 1).
    """
    pruebas = {
        "configuracion": (
            "INSERT INTO configuracion (clave, valor) "
            "SELECT 'x', JSON_OBJECT() FROM DUAL WHERE 1 = 0"
        ),
        "usuarios": (
            "INSERT INTO usuarios (nombre, email, password_hash, rol) "
            "SELECT 'x', 'x', 'x', 'admin' FROM DUAL WHERE 1 = 0"
        ),
        "auditoria": (
            "INSERT INTO auditoria (accion, entidad) SELECT 'x.x', 'x' FROM DUAL WHERE 1 = 0"
        ),
    }
    faltantes = []
    with engine.connect() as conexion:
        for tabla, sql in pruebas.items():
            transaccion = conexion.begin()
            try:
                conexion.execute(text(sql))
            except DBAPIError:
                faltantes.append(tabla)
            finally:
                transaccion.rollback()  # nada de esto se confirma
    return faltantes


def instalar(session: Session, datos: DatosInstalacion, *, version: str) -> Usuario:
    """Crea la configuración y el administrador. Debe ejecutarse dentro de una transacción."""
    if ya_instalado(session):
        raise ConflictoError(
            "El sistema ya está instalado: no se modifica ningún dato existente.",
            code="ya_instalado",
        )
    datos = validar(datos)
    ahora = ahora_utc()

    admin = Usuario(
        nombre=datos.admin_nombre,
        email=datos.admin_email,
        password_hash=passwords.hashear(datos.admin_password),
        rol="admin",
    )
    session.add(admin)
    session.flush()

    configuracion = {
        "negocio": {"nombre": datos.negocio_nombre, "cuit": datos.negocio_cuit or None},
        "moneda": {
            "codigo": datos.moneda_codigo,
            "simbolo": datos.moneda_simbolo,
            "decimales": 2,
            "separador_miles": ".",
            "separador_decimal": ",",
        },
        "regional": {"zona_horaria": datos.zona_horaria},
        "instalacion": {"version": version, "instalado_en": ahora.isoformat() + "Z"},
    }
    if datos.descuento_maximo:
        configuracion[politicas.CLAVE] = {
            **politicas.POR_DEFECTO,
            "descuento_maximo_porcentaje": datos.descuento_maximo,
        }
    for clave, valor in configuracion.items():
        session.add(Configuracion(clave=clave, valor=valor, actualizado_por=admin.id))

    auditoria.registrar(
        session,
        "sistema.instalar",
        "sistema",
        despues={
            "version": version,
            "negocio": configuracion["negocio"],
            "moneda": datos.moneda_codigo,
            "descuento_maximo_porcentaje": datos.descuento_maximo or None,
            "administrador": {"id": admin.id, "email": admin.email},
        },
        usuario_id=admin.id,
    )
    session.flush()
    return admin

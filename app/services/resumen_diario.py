"""Resumen diario de ventas por correo para destinatarios INTERNOS.

- Los destinatarios son usuarios activos del sistema (se eligen por su email): un resumen
  de ventas nunca sale hacia direcciones externas.
- El rol se evalúa al momento de enviar: quien puede ver costos (administrador) recibe la
  versión con costo y margen; el resto, la versión sin costos. Son dos correos distintos,
  así una dirección sin permiso nunca recibe los costos, ni siquiera en copia oculta.
- Un usuario desactivado deja de recibirlo aunque siga en la lista.
- Cada día se envía una sola vez (queda registrado en la auditoría); ``forzar`` reenvía.
- La configuración (activo, destinatarios) vive en la tabla ``configuracion``, clave
  ``resumen_diario``: no requiere cambios de esquema.
"""

from __future__ import annotations

from datetime import date, timedelta

from flask import current_app, render_template
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import precision
from app.errors import ValidacionError
from app.models import Auditoria, Configuracion, Usuario
from app.security.permisos import permisos_de
from app.services import auditoria, avisos, correo, informes, stock
from app.services.salida_correo import Lote
from app.validacion import normalizar_email

CLAVE = "resumen_diario"
POR_DEFECTO = {"activo": False, "destinatarios": []}
ACCION = "aviso.resumen_diario"
PERMISO_COSTOS = "productos.ver_costos"
MAX_PRODUCTOS = 5


def obtener_configuracion(session: Session) -> dict:
    registro = session.get(Configuracion, CLAVE)
    return {**POR_DEFECTO, **(registro.valor if registro else {})}


def _usuarios_por_email(session: Session, emails: list[str]) -> dict[str, Usuario]:
    if not emails:
        return {}
    usuarios = session.scalars(select(Usuario).where(func.lower(Usuario.email).in_(emails))).all()
    return {u.email.lower(): u for u in usuarios}


def guardar_configuracion(session: Session, datos: dict, *, actor_id: int) -> dict:
    destinatarios: list[str] = []
    errores: list[str] = []
    for direccion in datos.get("destinatarios", []):
        normalizada = normalizar_email(direccion)
        if normalizada is None:
            errores.append(f"Inválido: {direccion}")
        elif normalizada not in destinatarios:
            destinatarios.append(normalizada)
    usuarios = _usuarios_por_email(session, destinatarios)
    for email in destinatarios:
        usuario = usuarios.get(email)
        if usuario is None or not usuario.activo:
            errores.append(f"{email} no es un usuario activo del sistema.")
    if errores:
        raise ValidacionError(details={"campos": {"destinatarios": errores}})

    nuevo = {"activo": bool(datos.get("activo", False)), "destinatarios": destinatarios}
    registro = session.get(Configuracion, CLAVE, with_for_update=True)
    antes = dict(registro.valor) if registro else None
    if registro is None:
        session.add(Configuracion(clave=CLAVE, valor=nuevo, actualizado_por=actor_id))
    else:
        registro.valor = nuevo
        registro.actualizado_por = actor_id
    auditoria.registrar(
        session,
        "resumen_diario.configurar",
        "configuracion",
        antes=antes,
        despues=nuevo,
        usuario_id=actor_id,
    )
    return nuevo


def destinatarios_por_audiencia(session: Session) -> dict[str, list[str]]:
    """{"con_costos": [...], "sin_costos": [...]} según el rol ACTUAL de cada usuario."""
    configurados = obtener_configuracion(session)["destinatarios"]
    grupos: dict[str, list[str]] = {"con_costos": [], "sin_costos": []}
    for email, usuario in sorted(_usuarios_por_email(session, configurados).items()):
        if not usuario.activo:
            continue
        clave = "con_costos" if PERMISO_COSTOS in permisos_de(usuario.rol) else "sin_costos"
        grupos[clave].append(email)
    return grupos


def _formato_moneda(session: Session):
    registro = session.get(Configuracion, "moneda")
    valor = (registro.valor if registro else None) or {}
    simbolo = valor.get("simbolo") or "$"
    miles = valor.get("separador_miles") or "."
    decimal = valor.get("separador_decimal") or ","

    def formatear(importe) -> str:
        cantidad = precision.dinero(importe or 0)
        signo = "-" if cantidad < 0 else ""
        entero, _, centavos = f"{abs(cantidad):.2f}".partition(".")
        grupos = f"{int(entero):,}".replace(",", miles)
        return f"{signo}{simbolo} {grupos}{decimal}{centavos}"

    return formatear


def dia_por_defecto(session: Session) -> date:
    """Ayer en la zona horaria del negocio: el último día completo."""
    return informes.hoy_local(stock.zona_horaria_negocio(session)) - timedelta(days=1)


def datos_del_dia(session: Session, fecha: date, *, ver_costos: bool) -> dict:
    zona = stock.zona_horaria_negocio(session)
    ventas = informes.resumen_ventas(
        session, desde=fecha, hasta=fecha, zona=zona, agrupar="metodo_pago", ver_costos=ver_costos
    )
    productos = informes.mas_vendidos(
        session, desde=fecha, hasta=fecha, zona=zona, limite=MAX_PRODUCTOS, ver_costos=ver_costos
    )
    alertas = informes.indicadores_stock(session, ver_costos=False)
    return {
        "fecha": fecha,
        "totales": ventas["totales"],
        "anuladas": ventas["anuladas"],
        "por_pago": [g for g in ventas["serie"] if g["cantidad_ventas"]],
        "productos": productos,
        "stock": alertas,
        "ver_costos": ver_costos,
    }


def armar(session: Session, fecha: date) -> list[tuple[str, correo.Mensaje]]:
    """Un mensaje por audiencia que tenga destinatarios: [(audiencia, mensaje), ...]."""
    negocio = avisos.nombre_negocio(session)
    responder_a = avisos.obtener_configuracion(session)["responder_a"]
    moneda = _formato_moneda(session)
    mensajes = []
    for audiencia, emails in destinatarios_por_audiencia(session).items():
        if not emails:
            continue
        contexto = {
            **datos_del_dia(session, fecha, ver_costos=audiencia == "con_costos"),
            "negocio": negocio,
            "moneda": moneda,
        }
        mensajes.append(
            (
                audiencia,
                correo.Mensaje(
                    destinatarios=emails,
                    asunto=f"[{negocio}] Ventas del {fecha:%d/%m/%Y}: "
                    f"{contexto['totales']['cantidad_ventas']} venta(s), "
                    f"{moneda(contexto['totales']['importe_total'])}",
                    texto=render_template("correos/resumen_diario.txt", **contexto),
                    html=render_template("correos/resumen_diario.html", **contexto),
                    responder_a=responder_a,
                ),
            )
        )
    return mensajes


def ya_enviado(session: Session, fecha: date) -> bool:
    return (
        session.scalar(
            select(func.count())
            .select_from(Auditoria)
            .where(
                Auditoria.entidad == CLAVE,
                Auditoria.entidad_id == int(fecha.strftime("%Y%m%d")),
                Auditoria.accion == ACCION,
            )
        )
        > 0
    )


def vista_previa(session: Session, fecha: date) -> dict:
    return {
        "fecha": fecha,
        "mensajes": [
            {
                "audiencia": audiencia,
                "incluye_costos": audiencia == "con_costos",
                "destinatarios": m.destinatarios,
                "asunto": m.asunto,
                "texto": m.texto,
            }
            for audiencia, m in armar(session, fecha)
        ],
    }


def enviar(
    session: Session, fecha: date, *, forzar: bool = False, usuario_id: int | None = None
) -> Lote | dict:
    """Serializar las reservas de un mismo día, incluso entre API y tarea programada."""
    dia = int(fecha.strftime("%Y%m%d"))
    session.get(Configuracion, CLAVE, with_for_update=True, populate_existing=True)
    if not forzar and ya_enviado(session, fecha):
        return {"enviado": False, "motivo": f"El resumen del {fecha:%d/%m/%Y} ya se envió."}
    if not forzar and session.scalar(
        select(Auditoria.id)
        .where(
            Auditoria.entidad == CLAVE,
            Auditoria.entidad_id == dia,
            Auditoria.accion == "aviso.reserva_resumen",
        )
        .limit(1)
    ):
        return {"enviado": False, "motivo": "Envío pendiente o incierto. Verificá antes de forzar."}
    mensajes = armar(session, fecha)
    if not mensajes:
        return {"enviado": False, "motivo": "No hay destinatarios activos configurados."}
    if current_app.config["MAIL_MODO"] != "desactivado":
        auditoria.registrar(session, "aviso.reserva_resumen", CLAVE, dia, usuario_id=usuario_id)

    def finalizar(session, entregas):
        resultados = [
            {
                "audiencia": audiencia,
                "modo": r.modo,
                "enviado": r.enviado,
                "destinatarios": r.destinatarios,
            }
            for (audiencia, _), r in zip(mensajes, entregas, strict=True)
        ]
        modo = resultados[0]["modo"]
        if modo != "desactivado":  # con el correo desactivado no cuenta como enviado
            auditoria.registrar(
                session,
                ACCION,
                CLAVE,
                int(fecha.strftime("%Y%m%d")),
                despues={"fecha": fecha.isoformat(), "envios": resultados, "forzado": forzar},
                usuario_id=usuario_id,
            )
        return {
            "enviado": any(r["enviado"] for r in resultados),
            "modo": modo,
            "fecha": fecha,
            "envios": resultados,
            "motivo": "MAIL_MODO=desactivado: no se envió nada." if modo == "desactivado" else None,
        }

    return Lote([m for _, m in mensajes], finalizar)

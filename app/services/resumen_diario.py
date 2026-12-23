"""Resumen diario de ventas por correo para destinatarios INTERNOS.

- Los destinatarios son usuarios activos del sistema (se eligen por su email): un resumen
  de ventas nunca sale hacia direcciones externas.
- El rol se evalúa al momento de enviar: quien puede ver costos (administrador) recibe la
  versión con costo y margen; el resto, la versión sin costos. Son dos correos distintos,
  así una dirección sin permiso nunca recibe los costos, ni siquiera en copia oculta.
- Un usuario desactivado deja de recibirlo aunque siga en la lista.
- Cada persona recibe el resumen de un día una sola vez. La auditoría guarda, por correo, a
  quiénes les llegó, a quiénes no y de quiénes no hay certeza (por id de usuario). Volver a
  enviar alcanza solo a quienes falta y el fallo está confirmado; ``forzar`` reenvía a todos.
- La configuración (activo, destinatarios) vive en la tabla ``configuracion``, clave
  ``resumen_diario``: no requiere cambios de esquema.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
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
RESERVA = "aviso.reserva_resumen"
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


def armar(
    session: Session, fecha: date, *, excluir: frozenset[str] = frozenset()
) -> list[tuple[str, correo.Mensaje]]:
    """Un mensaje por audiencia que tenga destinatarios: [(audiencia, mensaje), ...]."""
    negocio = avisos.nombre_negocio(session)
    responder_a = avisos.obtener_configuracion(session)["responder_a"]
    moneda = _formato_moneda(session)
    mensajes = []
    for audiencia, configurados in destinatarios_por_audiencia(session).items():
        emails = [e for e in configurados if e not in excluir]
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


@dataclass(frozen=True)
class EstadoDia:
    """Qué pasó con el resumen de un día, por usuario, según la auditoría."""

    recibido: frozenset[int]
    incierto: frozenset[int]
    # Registros anteriores a guardar el resultado por persona: valen para todos.
    anterior: str | None = None  # "enviado" | "incierto"


def estado_del_dia(session: Session, fecha: date) -> EstadoDia:
    recibido: set[int] = set()
    # Reservas sin resolver de cada persona: un reenvío que falló no aclara el anterior.
    dudas: Counter[int] = Counter()
    anterior = None
    registros = session.execute(
        select(Auditoria.accion, Auditoria.datos_despues)
        .where(
            Auditoria.entidad == CLAVE,
            Auditoria.entidad_id == _dia(fecha),
            Auditoria.accion.in_((ACCION, RESERVA)),
        )
        .order_by(Auditoria.id)
    )
    for accion, datos in registros:
        datos = datos or {}
        if "usuarios" not in datos:
            anterior = "enviado" if accion == ACCION else anterior or "incierto"
        elif accion == RESERVA:
            dudas.update(datos["usuarios"])
        elif datos["estado"] != "incierto":
            dudas.subtract(datos["usuarios"])
            recibido |= set(datos["recibieron"])
    # Un reenvío forzado que quedó en duda no cambia que ya lo había recibido.
    incierto = frozenset(uid for uid, n in dudas.items() if n > 0) - recibido
    return EstadoDia(frozenset(recibido), incierto, anterior)


def _dia(fecha: date) -> int:
    return int(fecha.strftime("%Y%m%d"))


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


def _no_enviado(motivo: str, *, puede_forzar: bool = False) -> dict:
    return {"enviado": False, "motivo": motivo, "puede_forzar": puede_forzar}


def enviar(
    session: Session, fecha: date, *, forzar: bool = False, usuario_id: int | None = None
) -> Lote | dict:
    """Serializar las reservas de un mismo día, incluso entre API y tarea programada."""
    session.get(Configuracion, CLAVE, with_for_update=True, populate_existing=True)
    grupos = destinatarios_por_audiencia(session)
    emails = [e for grupo in grupos.values() for e in grupo]
    ids = {email: u.id for email, u in _usuarios_por_email(session, emails).items()}
    if not ids:
        return _no_enviado("No hay destinatarios activos configurados.")
    ya_se_envio = f"El resumen del {fecha:%d/%m/%Y} ya se envió."
    sin_confirmar = "Envío pendiente o incierto. Verificá si llegó antes de forzar."
    excluir: frozenset[str] = frozenset()
    estado = estado_del_dia(session, fecha)
    if not forzar:
        if estado.anterior:
            return _no_enviado(
                ya_se_envio if estado.anterior == "enviado" else sin_confirmar, puede_forzar=True
            )
        excluir = frozenset(
            e for e, uid in ids.items() if uid in estado.recibido or uid in estado.incierto
        )
        if len(excluir) == len(ids):
            hay_dudas = any(uid in estado.incierto for uid in ids.values())
            return _no_enviado(sin_confirmar if hay_dudas else ya_se_envio, puede_forzar=True)
    sin_certeza = sorted(e for e in excluir if ids[e] in estado.incierto)
    mensajes = armar(session, fecha, excluir=excluir)
    registra = current_app.config["MAIL_MODO"] != "desactivado"

    def usuarios(indice: int) -> list[int]:
        return sorted(ids[e] for e in mensajes[indice][1].destinatarios)

    if registra:
        for indice, (audiencia, _) in enumerate(mensajes):
            auditoria.registrar(
                session,
                RESERVA,
                CLAVE,
                _dia(fecha),
                despues={"audiencia": audiencia, "usuarios": usuarios(indice)},
                usuario_id=usuario_id,
            )

    def registrar(session: Session, indice: int, resultado: correo.ResultadoEnvio) -> None:
        if not registra:  # con el correo desactivado no cuenta como enviado
            return
        rechazados = {email for email, _ in resultado.rechazados}
        recibieron = (
            []
            if resultado.error
            else sorted(ids[e] for e in mensajes[indice][1].destinatarios if e not in rechazados)
        )
        auditoria.registrar(
            session,
            ACCION,
            CLAVE,
            _dia(fecha),
            despues={
                "fecha": fecha.isoformat(),
                "audiencia": mensajes[indice][0],
                "forzado": forzar,
                "usuarios": usuarios(indice),
                "recibieron": recibieron,
                **resultado.detalle(),
            },
            usuario_id=usuario_id,
        )

    def finalizar(session: Session, entregas: list[correo.ResultadoEnvio]) -> dict:
        envios = [
            {"audiencia": audiencia, **r.detalle()}
            for (audiencia, _), r in zip(mensajes, entregas, strict=True)
        ]
        modo = entregas[0].modo
        return {
            "enviado": any(e["enviado"] for e in envios),
            "modo": modo,
            "fecha": fecha,
            "envios": envios,
            "omitidos_sin_confirmar": sin_certeza,
            "motivo": None if registra else "MAIL_MODO=desactivado: no se envió nada.",
        }

    return Lote([m for _, m in mensajes], finalizar, registrar)

"""Avisos por correo: alertas de stock para el negocio y pedidos de reposición a proveedores.

La configuración de avisos (destinatarios, activación) es de cada instalación y se guarda
en la tabla ``configuracion`` (clave ``avisos``). Los correos nunca incluyen costos.
"""

from __future__ import annotations

from flask import current_app, render_template
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import NoEncontradoError, ValidacionError
from app.models import (
    Auditoria,
    Configuracion,
    ProductoProveedor,
    Proveedor,
    Usuario,
    Variante,
)
from app.services import auditoria, correo, informes, stock
from app.services.salida_correo import Lote
from app.validacion import normalizar_email

CLAVE = "avisos"
POR_DEFECTO = {"activo": False, "destinatarios_stock": [], "responder_a": None}
# Filas que se detallan en el aviso general. Los totales cuentan todas y el correo dice cuántas
# quedaron afuera. Los pedidos a proveedores no tienen límite: van completos.
MAX_ALERTAS = 500
ACCION_STOCK = "aviso.stock"
RESERVA_STOCK = "aviso.reserva_stock"


def obtener_configuracion(session: Session) -> dict:
    registro = session.get(Configuracion, CLAVE)
    return {**POR_DEFECTO, **(registro.valor if registro else {})}


def guardar_configuracion(session: Session, datos: dict, *, actor_id: int) -> dict:
    errores: dict[str, list[str]] = {}
    destinatarios = []
    for direccion in datos.get("destinatarios_stock", []):
        normalizada = normalizar_email(direccion)
        if normalizada is None:
            errores.setdefault("destinatarios_stock", []).append(f"Inválido: {direccion}")
        elif normalizada not in destinatarios:
            destinatarios.append(normalizada)
    responder_a = datos.get("responder_a")
    if responder_a:
        responder_a = normalizar_email(responder_a)
        if responder_a is None:
            errores["responder_a"] = ["Email inválido."]
    if errores:
        raise ValidacionError(details={"campos": errores})

    registro = session.get(Configuracion, CLAVE, with_for_update=True)
    antes = dict(registro.valor) if registro else None
    nuevo = {
        "activo": bool(datos.get("activo", False)),
        "destinatarios_stock": destinatarios,
        "responder_a": responder_a or None,
    }
    if registro is None:
        session.add(Configuracion(clave=CLAVE, valor=nuevo, actualizado_por=actor_id))
    else:
        registro.valor = nuevo
        registro.actualizado_por = actor_id
    auditoria.registrar(
        session,
        "avisos.configurar",
        "configuracion",
        antes=antes,
        despues=nuevo,
        usuario_id=actor_id,
    )
    return nuevo


def nombre_negocio(session: Session) -> str:
    registro = session.get(Configuracion, "negocio")
    return (
        (registro.valor or {}).get("nombre") if registro else None
    ) or "[nombre del negocio a completar]"


def _alertas(
    session: Session, *, proveedor_id: int | None = None, limite: int | None = None
) -> list[dict]:
    consulta = informes.consulta_alertas()
    if proveedor_id is not None:
        consulta = consulta.where(
            Variante.producto_id.in_(
                select(ProductoProveedor.producto_id).where(
                    ProductoProveedor.proveedor_id == proveedor_id
                )
            )
        )
    return [
        informes.serializar_alerta(fila[0], fila[1], fila.categoria_nombre, [])
        for fila in session.execute(consulta.limit(limite))
    ]


def _contar_alertas(session: Session, tipo: str) -> int:
    consulta = informes.consulta_alertas(tipo=tipo).order_by(None)
    return session.scalar(select(func.count()).select_from(consulta.subquery()))


def armar_aviso_stock(session: Session) -> correo.Mensaje | None:
    """Resumen de agotados y stock bajo para los destinatarios configurados (o None si no hay)."""
    configuracion = obtener_configuracion(session)
    alertas = _alertas(session, limite=MAX_ALERTAS)
    if not alertas:
        return None
    negocio = nombre_negocio(session)
    agotadas = _contar_alertas(session, "agotado")
    bajas = _contar_alertas(session, "bajo")
    contexto = {
        "negocio": negocio,
        "alertas": alertas,
        "agotadas": agotadas,
        "bajas": bajas,
        "omitidas": max(0, agotadas + bajas - len(alertas)),
    }
    return correo.Mensaje(
        destinatarios=configuracion["destinatarios_stock"],
        asunto=f"[{negocio}] Stock: {agotadas} agotado(s) y {contexto['bajas']} con stock bajo",
        texto=render_template("correos/stock.txt", **contexto),
        html=render_template("correos/stock.html", **contexto),
        responder_a=configuracion["responder_a"],
    )


def armar_pedido_reposicion(session: Session, proveedor_id: int) -> correo.Mensaje:
    proveedor = session.get(Proveedor, proveedor_id)
    if proveedor is None:
        raise NoEncontradoError("El proveedor no existe.")
    if not proveedor.email:
        raise ValidacionError(
            "El proveedor no tiene email cargado.",
            details={"campos": {"email": ["Cargá el email del proveedor."]}},
        )
    alertas = [a for a in _alertas(session, proveedor_id=proveedor.id) if a["reposicion_sugerida"]]
    if not alertas:
        raise ValidacionError(
            "No hay productos de este proveedor que necesiten reposición.", code="sin_reposicion"
        )
    negocio = nombre_negocio(session)
    configuracion = obtener_configuracion(session)
    contexto = {"negocio": negocio, "proveedor": proveedor, "alertas": alertas}
    return correo.Mensaje(
        destinatarios=[proveedor.email],
        asunto=f"Pedido de reposición — {negocio}",
        texto=render_template("correos/reposicion.txt", **contexto),
        html=render_template("correos/reposicion.html", **contexto),
        responder_a=configuracion["responder_a"],
    )


def vista_previa(mensaje: correo.Mensaje | None) -> dict:
    if mensaje is None:
        return {"hay_aviso": False}
    return {
        "hay_aviso": True,
        "destinatarios": mensaje.destinatarios,
        "asunto": mensaje.asunto,
        "texto": mensaje.texto,
        "html": mensaje.html,
    }


def aviso_programado(session: Session, *, forzar: bool = False) -> Lote | dict:
    """Aviso de stock de la tarea programada: una vez por día, aunque corra dos veces.

    El bloqueo de la configuración ordena las ejecuciones simultáneas; la reserva se confirma
    antes de despachar. Un fallo confirmado permite reintentar ese día; uno incierto, no.
    """
    session.get(Configuracion, CLAVE, with_for_update=True, populate_existing=True)
    if not obtener_configuracion(session)["activo"]:
        return {"enviado": False, "motivo": "Avisos desactivados en la configuración."}
    dia = int(informes.hoy_local(stock.zona_horaria_negocio(session)).strftime("%Y%m%d"))
    if not forzar:
        estados = [
            (datos or {}).get("estado", "reservado")
            for datos in session.scalars(
                select(Auditoria.datos_despues).where(
                    Auditoria.entidad == "correo",
                    Auditoria.entidad_id == dia,
                    Auditoria.accion.in_((ACCION_STOCK, RESERVA_STOCK)),
                )
            )
        ]
        # Un reenvío forzado que falló no borra que antes ya se envió ni aclara una duda previa.
        if any(e not in ("reservado", "incierto", "fallido") for e in estados):
            return {"enviado": False, "motivo": "El aviso de hoy ya se envió."}
        if estados.count("reservado") > estados.count("fallido"):
            return {
                "enviado": False,
                "motivo": "El aviso de hoy está en curso o quedó sin confirmar. Verificá si llegó "
                "antes de reenviarlo con --forzar.",
            }
    mensaje = armar_aviso_stock(session)
    if mensaje is None:
        return {"enviado": False, "motivo": "No hay alertas de stock."}
    lote = enviar_y_auditar(session, mensaje, tipo="stock", usuario_id=None, dia=dia)
    if current_app.config["MAIL_MODO"] != "desactivado":
        auditoria.registrar(session, RESERVA_STOCK, "correo", dia)
    return lote


def enviar_y_auditar(
    session: Session,
    mensaje: correo.Mensaje,
    *,
    tipo: str,
    usuario_id: int | None,
    dia: int | None = None,
) -> Lote:
    def finalizar(session, resultados):
        [resultado] = resultados
        auditoria.registrar(
            session,
            f"aviso.{tipo}",
            "correo",
            # Con el correo desactivado no cuenta como el aviso del día.
            dia if resultado.estado != "desactivado" else None,
            despues={"asunto": mensaje.asunto, **resultado.detalle()},
            usuario_id=usuario_id,
        )
        return {**resultado.detalle(), "archivo": resultado.archivo}

    return Lote([mensaje], finalizar)


def enviar_prueba(session: Session, destinatario: str, *, usuario_id: int | None) -> Lote:
    """Correo de prueba de la configuración (respeta MAIL_MODO y queda en la auditoría)."""
    email = normalizar_email(destinatario)
    if email is None:
        raise ValidacionError(details={"campos": {"para": ["Email inválido."]}})
    solicitante = session.get(Usuario, usuario_id).nombre if usuario_id else "la consola"
    mensaje = correo.mensaje_prueba(
        email, negocio=nombre_negocio(session), solicitado_por=solicitante
    )
    return enviar_y_auditar(session, mensaje, tipo="prueba", usuario_id=usuario_id)

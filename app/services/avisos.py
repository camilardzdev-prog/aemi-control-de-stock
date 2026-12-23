"""Avisos por correo: alertas de stock para el negocio y pedidos de reposición a proveedores.

La configuración de avisos (destinatarios, activación) es de cada instalación y se guarda
en la tabla ``configuracion`` (clave ``avisos``). Los correos nunca incluyen costos.
"""

from __future__ import annotations

from flask import render_template
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import NoEncontradoError, ValidacionError
from app.models import Configuracion, ProductoProveedor, Proveedor, Usuario
from app.services import auditoria, correo, informes
from app.services.salida_correo import Lote
from app.validacion import normalizar_email

CLAVE = "avisos"
POR_DEFECTO = {"activo": False, "destinatarios_stock": [], "responder_a": None}
MAX_ALERTAS = 500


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


def _alertas(session: Session, *, producto_ids: set[int] | None = None) -> list[dict]:
    consulta = informes.consulta_alertas()
    filas = session.execute(consulta.limit(MAX_ALERTAS)).all()
    alertas = []
    for fila in filas:
        variante = fila[0]
        if producto_ids is not None and variante.producto_id not in producto_ids:
            continue
        alertas.append(informes.serializar_alerta(variante, fila[1], fila.categoria_nombre, []))
    return alertas


def armar_aviso_stock(session: Session) -> correo.Mensaje | None:
    """Resumen de agotados y stock bajo para los destinatarios configurados (o None si no hay)."""
    configuracion = obtener_configuracion(session)
    alertas = _alertas(session)
    if not alertas:
        return None
    negocio = nombre_negocio(session)
    agotadas = sum(1 for a in alertas if a["estado"] == "agotado")
    contexto = {
        "negocio": negocio,
        "alertas": alertas,
        "agotadas": agotadas,
        "bajas": len(alertas) - agotadas,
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
    productos = set(
        session.scalars(
            select(ProductoProveedor.producto_id).where(
                ProductoProveedor.proveedor_id == proveedor.id
            )
        )
    )
    alertas = [a for a in _alertas(session, producto_ids=productos) if a["reposicion_sugerida"]]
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


def enviar_y_auditar(
    session: Session, mensaje: correo.Mensaje, *, tipo: str, usuario_id: int | None
) -> Lote:
    def finalizar(session, resultados):
        [resultado] = resultados
        auditoria.registrar(
            session,
            f"aviso.{tipo}",
            "correo",
            despues={
                "asunto": mensaje.asunto,
                "destinatarios": resultado.destinatarios,
                "modo": resultado.modo,
                "enviado": resultado.enviado,
            },
            usuario_id=usuario_id,
        )
        return {
            "modo": resultado.modo,
            "enviado": resultado.enviado,
            "destinatarios": resultado.destinatarios,
            "archivo": resultado.archivo,
        }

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

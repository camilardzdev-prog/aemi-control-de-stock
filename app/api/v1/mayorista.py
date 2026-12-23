"""Operativa mayorista: clientes, listas de precios y escalas, presentaciones, cotización,
pedidos/presupuestos con reserva y cuenta corriente (cobros).

Ningún endpoint de este módulo devuelve costos ni márgenes: precios de venta, cantidades,
saldos y cobros. Los costos siguen visibles solo en las vistas que exigen
``productos.ver_costos``.
"""

from __future__ import annotations

from flask import request

from app.api.decoradores import idempotente
from app.api.parametros import activo_pedido, entero_de, opcion_de, periodo_pedido
from app.api.respuestas import ok, paginado, parametro_orden, parametros_paginacion
from app.api.v1 import bp
from app.api.v1.ventas import clave_uuid
from app.errors import NoEncontradoError, PermisoDenegadoError, ValidacionError
from app.extensions import db
from app.models import Cliente, ListaPrecios, Pedido, Variante
from app.models.mayorista import ESTADOS_PEDIDO
from app.schemas import cargar
from app.schemas.mayorista import (
    ClienteActualizarEsquema,
    ClienteEsquema,
    CobroEsquema,
    ConvertirPedidoEsquema,
    CotizacionEsquema,
    EscalaEsquema,
    ListaActualizarEsquema,
    ListaEsquema,
    MotivoEsquema,
    PedidoNuevoEsquema,
    PresentacionActualizarEsquema,
    PresentacionEsquema,
)
from app.security.contexto import usuario_actual_id
from app.security.permisos import puede, requiere_permiso
from app.services import clientes, cuentas, idempotencia, pedidos, precios, reservas, ventas
from app.services.transacciones import ejecutar_transaccion


# ------------------------------------------------------------------ clientes
@bp.get("/clientes")
@requiere_permiso("clientes.ver")
def clientes_listar():
    texto = (request.args.get("q") or "").strip()[:100]
    condicion = request.args.get("condicion") or None
    if condicion and condicion not in ("contado", "cuenta_corriente"):
        raise ValidacionError(
            details={"campos": {"condicion": "Valores: contado, cuenta_corriente"}}
        )
    consulta = clientes.consulta(texto, request.args.get("activo", "1"), condicion)
    consulta = consulta.order_by(*parametro_orden({"nombre": Cliente.nombre}, "nombre"), Cliente.id)
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda c: clientes.serializar_con_lista(db.session, c),
    )


@bp.get("/clientes/<int:cliente_id>")
@requiere_permiso("clientes.ver")
def clientes_detalle(cliente_id: int):
    cliente = db.session.get(Cliente, cliente_id)
    if cliente is None:
        raise NoEncontradoError("El cliente no existe.")
    datos = clientes.serializar_con_lista(db.session, cliente)
    datos["pedidos_abiertos"] = pedidos.contar_abiertos(db.session, cliente.id)
    if puede("cuentas.ver"):
        datos["saldo"] = cuentas.saldo_cliente(db.session, cliente.id)
    return ok(datos)


@bp.post("/clientes")
@requiere_permiso("clientes.editar")
@idempotente("clientes.crear")
def clientes_crear(payload, session):
    datos = cargar(ClienteEsquema(), payload)
    cliente = clientes.crear(session, datos, actor_id=usuario_actual_id())
    return 201, clientes.serializar_con_lista(session, cliente)


@bp.patch("/clientes/<int:cliente_id>")
@requiere_permiso("clientes.editar")
@idempotente("clientes.actualizar")
def clientes_actualizar(payload, session, cliente_id: int):
    cambios = cargar(ClienteActualizarEsquema(), payload)
    cliente = clientes.actualizar(session, cliente_id, cambios, actor_id=usuario_actual_id())
    return 200, clientes.serializar_con_lista(session, cliente)


@bp.get("/clientes/<int:cliente_id>/cuenta")
@requiere_permiso("cuentas.ver")
def clientes_cuenta(cliente_id: int):
    cliente = db.session.get(Cliente, cliente_id)
    if cliente is None:
        raise NoEncontradoError("El cliente no existe.")
    return ok(
        {
            **cuentas.resumen(db.session, cliente),
            "movimientos": cuentas.estado_de_cuenta(db.session, cliente.id),
        }
    )


# ------------------------------------------------------------------ listas de precios
@bp.get("/listas-precios")
@requiere_permiso("productos.ver")
def listas_listar():
    consulta = precios.consulta_listas(activo_pedido())
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda f: precios.serializar_lista(f[0], int(f[1])),
        escalares=False,
    )


@bp.post("/listas-precios")
@requiere_permiso("precios.editar")
@idempotente("listas.crear")
def listas_crear(payload, session):
    datos = cargar(ListaEsquema(), payload)
    return 201, precios.serializar_lista(
        precios.crear_lista(session, datos, actor_id=usuario_actual_id())
    )


@bp.patch("/listas-precios/<int:lista_id>")
@requiere_permiso("precios.editar")
@idempotente("listas.actualizar")
def listas_actualizar(payload, session, lista_id: int):
    cambios = cargar(ListaActualizarEsquema(), payload)
    return 200, precios.serializar_lista(
        precios.actualizar_lista(session, lista_id, cambios, actor_id=usuario_actual_id())
    )


@bp.get("/listas-precios/<int:lista_id>/escalas")
@requiere_permiso("productos.ver")
def escalas_listar(lista_id: int):
    lista = db.session.get(ListaPrecios, lista_id)
    if lista is None:
        raise NoEncontradoError("La lista de precios no existe.")
    return ok(
        {
            **precios.serializar_lista(lista),
            "escalas": precios.escalas_de_lista(db.session, lista.id),
        }
    )


@bp.put("/listas-precios/<int:lista_id>/escalas")
@requiere_permiso("precios.editar")
@idempotente("listas.escala")
def escalas_guardar(payload, session, lista_id: int):
    datos = cargar(EscalaEsquema(), payload)
    escala = precios.guardar_escala(session, lista_id, datos, actor_id=usuario_actual_id())
    return 200, {
        "id": escala.id,
        "cantidad_minima": escala.cantidad_minima,
        "precio": escala.precio,
    }


@bp.delete("/listas-precios/<int:lista_id>/escalas/<int:escala_id>")
@requiere_permiso("precios.editar")
def escalas_quitar(lista_id: int, escala_id: int):
    db.session.rollback()
    ejecutar_transaccion(
        lambda s: precios.quitar_escala(s, lista_id, escala_id, actor_id=usuario_actual_id())
    )
    return ok({"id": escala_id, "quitada": True})


# ------------------------------------------------------------------ presentaciones
@bp.get("/variantes/<int:variante_id>/presentaciones")
@requiere_permiso("productos.ver")
def presentaciones_listar(variante_id: int):
    if db.session.get(Variante, variante_id) is None:
        raise NoEncontradoError("La variante no existe.")
    return ok(
        precios.presentaciones_de(
            db.session, variante_id, solo_activas=request.args.get("activas") == "1"
        )
    )


@bp.post("/variantes/<int:variante_id>/presentaciones")
@requiere_permiso("productos.editar")
@idempotente("presentaciones.crear")
def presentaciones_crear(payload, session, variante_id: int):
    datos = cargar(PresentacionEsquema(), payload)
    presentacion = precios.crear_presentacion(
        session, variante_id, datos, actor_id=usuario_actual_id()
    )
    return 201, precios.serializar_presentacion(presentacion)


@bp.patch("/presentaciones/<int:presentacion_id>")
@requiere_permiso("productos.editar")
@idempotente("presentaciones.actualizar")
def presentaciones_actualizar(payload, session, presentacion_id: int):
    cambios = cargar(PresentacionActualizarEsquema(), payload)
    presentacion = precios.actualizar_presentacion(
        session, presentacion_id, cambios, actor_id=usuario_actual_id()
    )
    return 200, precios.serializar_presentacion(presentacion)


# ------------------------------------------------------------------ cotización
@bp.post("/ventas/cotizar")
def ventas_cotizar():
    """Precios y subtotal que aplicaría el servidor (no guarda ni reserva nada)."""
    if not (puede("ventas.registrar") or puede("pedidos.registrar")):
        raise PermisoDenegadoError()
    datos = cargar(CotizacionEsquema(), request.get_json(silent=True))
    sesion = db.session
    variantes = precios.variantes_de(sesion, datos["items"])
    lineas = precios.lineas_desde_items(sesion, datos["items"], variantes)
    cliente = clientes.activo_o_error(sesion, datos.get("cliente_id"))
    lista = precios.resolver_lista(
        sesion,
        lista_id=datos.get("lista_id"),
        cliente=cliente,
        puede_elegir=puede("precios.editar"),
    )
    subtotal = precios.cotizar(sesion, lineas, lista=lista)
    return ok(
        {
            "lista": {"id": lista.id, "nombre": lista.nombre} if lista else None,
            "items": reservas.detalle_con_disponible(sesion, lineas),
            "subtotal": subtotal,
        }
    )


# ------------------------------------------------------------------ pedidos
@bp.get("/pedidos")
@requiere_permiso("pedidos.ver")
def pedidos_listar():
    consulta = pedidos.consulta(
        estado=opcion_de("estado", ESTADOS_PEDIDO),
        cliente_id=entero_de("cliente_id"),
        periodo=periodo_pedido(),
    )
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda pagina: pedidos.serializar_lista(db.session, pagina),
        por_lote=True,
    )


@bp.get("/pedidos/<int:pedido_id>")
@requiere_permiso("pedidos.ver")
def pedidos_detalle(pedido_id: int):
    pedido = db.session.get(Pedido, pedido_id)
    if pedido is None:
        raise NoEncontradoError("El pedido no existe.")
    return ok(pedidos.serializar(db.session, pedido))


@bp.get("/pedidos/<int:pedido_id>/cotizacion")
@requiere_permiso("pedidos.registrar")
def pedidos_cotizacion(pedido_id: int):
    """Importe con los precios actuales, para mostrarlo ANTES de convertir con recalcular."""
    pedido = db.session.get(Pedido, pedido_id)
    if pedido is None:
        raise NoEncontradoError("El pedido no existe.")
    return ok(pedidos.cotizar_actual(db.session, pedido))


@bp.post("/pedidos")
@requiere_permiso("pedidos.registrar")
@idempotente("pedidos.crear")
def pedidos_crear(payload, session):
    clave = clave_uuid()
    datos = cargar(PedidoNuevoEsquema(), payload)
    pedido = pedidos.crear(
        session,
        datos,
        usuario_id=usuario_actual_id(),
        clave=clave,
        hash_payload=idempotencia.hash_payload(payload),
        puede_elegir_lista=puede("precios.editar"),
    )
    return 201, pedidos.serializar(session, pedido)


@bp.post("/pedidos/<int:pedido_id>/reservar")
@requiere_permiso("pedidos.registrar")
@idempotente("pedidos.reservar")
def pedidos_reservar(payload, session, pedido_id: int):
    pedido = pedidos.reservar(session, pedido_id, usuario_id=usuario_actual_id())
    return 200, pedidos.serializar(session, pedido)


@bp.post("/pedidos/<int:pedido_id>/liberar")
@requiere_permiso("pedidos.registrar")
@idempotente("pedidos.liberar")
def pedidos_liberar(payload, session, pedido_id: int):
    pedido = pedidos.liberar(session, pedido_id, usuario_id=usuario_actual_id())
    return 200, pedidos.serializar(session, pedido)


@bp.post("/pedidos/<int:pedido_id>/cancelar")
@requiere_permiso("pedidos.registrar")
@idempotente("pedidos.cancelar")
def pedidos_cancelar(payload, session, pedido_id: int):
    datos = cargar(MotivoEsquema(), payload)
    pedido = pedidos.cancelar(session, pedido_id, datos["motivo"], usuario_id=usuario_actual_id())
    return 200, pedidos.serializar(session, pedido)


@bp.post("/pedidos/<int:pedido_id>/convertir")
@requiere_permiso("pedidos.registrar")
@idempotente("pedidos.convertir")
def pedidos_convertir(payload, session, pedido_id: int):
    if not puede("ventas.registrar"):
        raise PermisoDenegadoError("Convertir un pedido en venta requiere ventas.registrar.")
    clave = clave_uuid()
    datos = cargar(ConvertirPedidoEsquema(), payload)
    pedido, venta = pedidos.convertir(
        session,
        pedido_id,
        datos,
        usuario_id=usuario_actual_id(),
        clave=clave,
        hash_payload=idempotencia.hash_payload(payload),
        puede_credito=puede("ventas.credito"),
        sin_tope_descuento=puede("precios.editar"),
    )
    return 200, {
        "pedido": pedidos.serializar(session, pedido, con_items=False),
        "venta": ventas.serializar(session, venta, ver_costos=puede("productos.ver_costos")),
    }


# ------------------------------------------------------------------ cobros
@bp.get("/cobros")
@requiere_permiso("cuentas.ver")
def cobros_listar():
    consulta = cuentas.consulta_cobros(
        cliente_id=entero_de("cliente_id"),
        estado=opcion_de("estado", ("confirmado", "anulado")),
        periodo=periodo_pedido(),
    )
    return paginado(
        db.session,
        consulta,
        parametros_paginacion(),
        lambda pagina: cuentas.serializar_cobros(db.session, pagina),
        por_lote=True,
    )


@bp.post("/cobros")
@requiere_permiso("cobros.registrar")
@idempotente("cobros.crear")
def cobros_crear(payload, session):
    clave = clave_uuid()
    datos = cargar(CobroEsquema(), payload)
    cobro = cuentas.registrar_cobro(
        session,
        datos,
        usuario_id=usuario_actual_id(),
        clave=clave,
        hash_payload=idempotencia.hash_payload(payload),
    )
    return 201, cuentas.serializar_cobro(session, cobro)


@bp.post("/cobros/<int:cobro_id>/anular")
@requiere_permiso("cobros.anular")
@idempotente("cobros.anular")
def cobros_anular(payload, session, cobro_id: int):
    datos = cargar(MotivoEsquema(), payload)
    cobro = cuentas.anular_cobro(session, cobro_id, datos["motivo"], usuario_id=usuario_actual_id())
    return 200, cuentas.serializar_cobro(session, cobro)

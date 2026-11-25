"""Roles y permisos.

Regla: TODO se niega por defecto. Cada ruta exige sesión (app/security/auth.py) y, si
modifica o expone información sensible, un permiso explícito de esta matriz.
La matriz se documenta para el comprador en docs/PERMISOS.md (un test verifica que
ambos coincidan).
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps

from flask import g

from app.errors import PermisoDenegadoError

PERMISOS: dict[str, str] = {
    "productos.ver": "Ver productos, variantes y stock",
    "productos.ver_costos": "Ver precios de compra, márgenes y valor del inventario",
    "productos.editar": "Crear, editar y desactivar productos y variantes",
    "categorias.editar": "Crear y editar categorías",
    "ventas.registrar": "Registrar ventas",
    "ventas.ver": "Consultar ventas",
    "ventas.anular": "Anular ventas",
    "compras.registrar": "Registrar entradas por compra",
    "compras.ver": "Consultar compras y sus costos",
    "compras.anular": "Anular compras (devuelve al proveedor el stock que entró)",
    "stock.ajustar": "Registrar ajustes, pérdidas, dañados, devoluciones y conteos físicos",
    "movimientos.ver": "Consultar el historial de movimientos y la conciliación de stock",
    "proveedores.ver": "Ver proveedores",
    "proveedores.editar": "Crear y editar proveedores",
    "informes.ver": "Ver informes",
    "informes.exportar": "Exportar a Excel/CSV",
    "importacion.ejecutar": "Importar productos desde Excel/CSV",
    "usuarios.administrar": "Crear, editar, desactivar usuarios y restablecer contraseñas",
    "configuracion.administrar": "Datos del negocio, moneda y preferencias",
    "backups.administrar": "Crear y descargar copias de seguridad",
    "auditoria.ver": "Consultar el registro de auditoría",
    # Operativa mayorista (migración 0003)
    "clientes.ver": "Ver clientes y su historial de ventas y pedidos",
    "clientes.editar": "Crear y editar clientes (condición comercial y límite de crédito)",
    "precios.editar": "Crear listas de precios y escalas por cantidad; aplicar una lista a mano",
    "pedidos.ver": "Consultar pedidos y presupuestos",
    "pedidos.registrar": "Crear, reservar, convertir en venta y cancelar pedidos",
    "ventas.credito": "Vender a cuenta corriente",
    "cuentas.ver": "Consultar saldos y movimientos de cuenta corriente",
    "cobros.registrar": "Registrar cobros de cuenta corriente e imputarlos a ventas",
    "cobros.anular": "Anular cobros de cuenta corriente",
}

ROLES: dict[str, frozenset[str]] = {
    "admin": frozenset(PERMISOS),
    "empleado": frozenset(
        {
            "productos.ver",
            "ventas.registrar",
            "ventas.ver",
            "compras.registrar",
            "proveedores.ver",
            # Mayorista: arma presupuestos y pedidos (convertirlos exige ventas.registrar).
            "clientes.ver",
            "pedidos.ver",
            "pedidos.registrar",
        }
    ),
    # Vende, consulta ventas y cobra cuentas corrientes en el mostrador.
    "caja": frozenset(
        {
            "productos.ver",
            "ventas.registrar",
            "ventas.ver",
            "clientes.ver",
            "cuentas.ver",
            "cobros.registrar",
        }
    ),
    # Mercadería: compras (carga costos pero no consulta los históricos), ajustes,
    # conteos y movimientos. No ve márgenes ni valor del inventario.
    "deposito": frozenset(
        {
            "productos.ver",
            "compras.registrar",
            "stock.ajustar",
            "movimientos.ver",
            "proveedores.ver",
            "pedidos.ver",  # para preparar la mercadería de los pedidos
        }
    ),
    # Solo lectura para control. Nunca costos ni márgenes: sin productos.ver_costos ni
    # compras.ver (y la auditoría le oculta los datos de costo, ver api/v1/administracion).
    "auditor": frozenset(
        {
            "productos.ver",
            "ventas.ver",
            "movimientos.ver",
            "proveedores.ver",
            "informes.ver",
            "informes.exportar",
            "auditoria.ver",
            "clientes.ver",
            "pedidos.ver",
            "cuentas.ver",
        }
    ),
}

ETIQUETAS_ROL = {
    "admin": "Administrador",
    "empleado": "Empleado",
    "caja": "Caja",
    "deposito": "Depósito",
    "auditor": "Auditor",
}


def permisos_de(rol: str | None) -> frozenset[str]:
    return ROLES.get(rol or "", frozenset())


def puede(permiso: str) -> bool:
    """¿El usuario del request actual tiene el permiso? (False si no hay sesión)."""
    if permiso not in PERMISOS:
        raise ValueError(f"Permiso desconocido: {permiso}")
    return permiso in permisos_de(g.get("usuario_rol"))


def requiere_permiso(permiso: str):
    if permiso not in PERMISOS:
        raise ValueError(f"Permiso desconocido: {permiso}")

    def decorador(vista: Callable):
        @wraps(vista)
        def envoltura(*args, **kwargs):
            if not puede(permiso):
                raise PermisoDenegadoError()
            return vista(*args, **kwargs)

        envoltura.permiso_requerido = permiso  # usado por los tests de cobertura
        return envoltura

    return decorador

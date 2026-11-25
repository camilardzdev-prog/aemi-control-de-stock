"""Modelos de datos (mapeo del esquema MySQL definido en migrations/versions/0001)."""

from app.database import Base
from app.models.categoria import Categoria
from app.models.compra import Compra, DetalleCompra
from app.models.mayorista import (
    Cliente,
    Cobro,
    DetallePedido,
    Imputacion,
    ListaPrecios,
    Pedido,
    PrecioLista,
    Presentacion,
)
from app.models.movimiento import MovimientoStock
from app.models.producto import Producto, Variante
from app.models.proveedor import ProductoProveedor, Proveedor
from app.models.sistema import Auditoria, Configuracion, Idempotencia, Importacion, Secuencia
from app.models.usuario import Usuario
from app.models.venta import DetalleVenta, Venta

__all__ = [
    "Cliente",
    "Cobro",
    "DetallePedido",
    "Imputacion",
    "ListaPrecios",
    "Pedido",
    "PrecioLista",
    "Presentacion",
    "Auditoria",
    "Base",
    "Categoria",
    "Compra",
    "Configuracion",
    "DetalleCompra",
    "DetalleVenta",
    "Idempotencia",
    "Importacion",
    "MovimientoStock",
    "Producto",
    "ProductoProveedor",
    "Proveedor",
    "Secuencia",
    "Usuario",
    "Variante",
    "Venta",
]

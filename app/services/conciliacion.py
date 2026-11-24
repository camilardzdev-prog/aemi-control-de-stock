"""Conciliación del stock contra el libro mayor de movimientos.

Ambas consultas deben devolver CERO filas. Se usan en `flask stock verificar`
(Etapa 3), en un endpoint de administración (Etapa 6) y en los tests.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import Connection

# 1) Saldo: stock_actual debe ser igual a la suma de sus movimientos.
SQL_SALDOS_DESCUADRADOS = text(
    """
    SELECT v.id AS variante_id, v.sku, v.stock_actual,
           COALESCE(SUM(m.signo * m.cantidad), 0) AS stock_calculado
    FROM variantes v
    LEFT JOIN movimientos_stock m ON m.variante_id = v.id
    GROUP BY v.id, v.sku, v.stock_actual
    HAVING v.stock_actual <> stock_calculado
    """
)

# 2) Cadena: cada movimiento debe partir del saldo que dejó el anterior.
SQL_CADENA_ROTA = text(
    """
    SELECT t.id AS movimiento_id, t.variante_id, t.stock_anterior, t.posterior_previo
    FROM (
        SELECT m.id, m.variante_id, m.stock_anterior,
               LAG(m.stock_posterior) OVER (PARTITION BY m.variante_id ORDER BY m.id)
                   AS posterior_previo
        FROM movimientos_stock m
    ) t
    WHERE t.posterior_previo IS NOT NULL AND t.stock_anterior <> t.posterior_previo
    """
)


def _fila(fila) -> dict:
    # SUM() devuelve DECIMAL en MySQL: las cantidades de stock son enteras.
    return {k: int(v) if isinstance(v, Decimal) else v for k, v in fila._mapping.items()}


def verificar(conexion: Connection) -> dict[str, list[dict]]:
    saldos = [_fila(f) for f in conexion.execute(SQL_SALDOS_DESCUADRADOS)]
    cadena = [_fila(f) for f in conexion.execute(SQL_CADENA_ROTA)]
    return {"saldos_descuadrados": saldos, "cadena_rota": cadena}

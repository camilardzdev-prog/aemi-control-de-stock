"""Mide el informe de ventas antes y después de filtrar el período dentro de la subconsulta.

    .venv\\Scripts\\python.exe devtools\\medir_informe.py

Crea una base temporal propia, la llena con ventas ficticias (siempre las mismas: la semilla es
fija), comprueba que las dos consultas devuelvan lo mismo, las cronometra y borra la base. Usa la
cuenta de pruebas (STOCK_TEST_DB_*), que no puede ver la base del negocio. No acepta el nombre de
una base: si la que genera ya existiera, se detiene sin tocarla.
"""

from __future__ import annotations

import argparse
import os
import platform
import random
import re
import secrets
import statistics
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import Engine, create_engine, func, insert, select, text  # noqa: E402
from sqlalchemy.engine import URL, Connection  # noqa: E402

from app.config import (  # noqa: E402
    PROJECT_ROOT,
    engine_options,
    load_env_file,
    resolve_instance_path,
)
from app.models import DetalleVenta, Producto, Usuario, Variante, Venta  # noqa: E402
from app.services import informes, stock  # noqa: E402

PREFIJO = "aemicode_stock_test_medicion_"
ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
SEMILLA = 2026
ULTIMO_DIA = date(2026, 11, 30)
VENTAS_POR_DIA = 30
RENGLONES_POR_VENTA = 3
PRODUCTOS = 500
LOTE = 2000


def url_pruebas(base: str | None = None) -> URL:
    return URL.create(
        "mysql+pymysql",
        username=os.environ["STOCK_TEST_DB_USER"],
        password=os.environ.get("STOCK_TEST_DB_PASSWORD") or None,
        host=os.environ.get("STOCK_TEST_DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("STOCK_TEST_DB_PORT", "3306")),
        database=base,
        query={"charset": "utf8mb4"},
    )


# ------------------------------------------------------------------ base temporal
def crear_base(servidor: Engine) -> str:
    nombre = PREFIJO + secrets.token_hex(6)
    with servidor.connect() as c:
        # Sin IF NOT EXISTS: si ya hay una base con ese nombre, MySQL da error y no se toca.
        c.execute(text(f"CREATE DATABASE `{nombre}` CHARACTER SET utf8mb4"))
    return nombre


def borrar_base(servidor: Engine, nombre: str) -> None:
    if not re.fullmatch(PREFIJO + "[0-9a-f]{12}", nombre):
        raise RuntimeError(f"No se borra {nombre!r}: no la creó este programa.")
    with servidor.connect() as c:
        c.execute(text(f"DROP DATABASE `{nombre}`"))


def migrar(url: URL) -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes["configurar_logging"] = False
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")


# ------------------------------------------------------------------ datos ficticios
def _insertar(conexion: Connection, modelo, filas: list[dict]) -> None:
    for n in range(0, len(filas), LOTE):
        conexion.execute(insert(modelo), filas[n : n + LOTE])


def cargar(conexion: Connection, cantidad: int) -> None:
    """Escribe directo en las tablas: son datos para medir, sin movimientos de stock."""
    azar = random.Random(SEMILLA)  # noqa: S311 (datos repetibles, no claves)
    _insertar(
        conexion,
        Usuario,
        [
            {
                "id": 1,
                "nombre": "Persona Ficticia",
                "email": "medicion@example.com",
                "password_hash": "sin-acceso",
                "rol": "admin",
            }
        ],
    )
    _insertar(
        conexion,
        Producto,
        [{"id": n, "nombre": f"Producto {n}"} for n in range(1, PRODUCTOS + 1)],
    )
    costos = {n: azar.randrange(100, 5000) for n in range(1, PRODUCTOS + 1)}
    _insertar(
        conexion,
        Variante,
        [
            {
                "id": n,
                "producto_id": n,
                "sku": f"MED-{n:04d}",
                "precio_compra": costo,
                "precio_venta": costo * 2,
            }
            for n, costo in costos.items()
        ],
    )

    dias = -(-cantidad // VENTAS_POR_DIA)
    primer_dia = ULTIMO_DIA - timedelta(days=dias - 1)
    ventas, renglones = [], []
    for n in range(1, cantidad + 1):
        apertura, _ = stock.rango_utc(
            *[primer_dia + timedelta(days=(n - 1) // VENTAS_POR_DIA)] * 2, ZONA
        )
        subtotal = 0
        for variante_id in azar.sample(range(1, PRODUCTOS + 1), RENGLONES_POR_VENTA):
            unidades, precio = azar.randint(1, 5), costos[variante_id] * 2
            subtotal += unidades * precio
            renglones.append(
                {
                    "venta_id": n,
                    "variante_id": variante_id,
                    "cantidad": unidades,
                    "precio_unitario": precio,
                    "costo_unitario": costos[variante_id],
                    "subtotal": unidades * precio,
                }
            )
        ventas.append(
            {
                "id": n,
                "numero": n,
                "usuario_id": 1,
                "fecha": apertura + timedelta(seconds=azar.randrange(9 * 3600, 20 * 3600)),
                "subtotal": subtotal,
                "descuento": 0,
                "total": subtotal,
                "metodo_pago": azar.choice(("efectivo", "debito", "credito", "transferencia")),
                "clave_idempotencia": f"{n:036d}",
                "hash_payload": f"{n:064d}",
            }
        )
    _insertar(conexion, Venta, ventas)
    _insertar(conexion, DetalleVenta, renglones)
    conexion.commit()
    conexion.execute(text("ANALYZE TABLE ventas, detalle_ventas")).all()


# ------------------------------------------------------------------ consultas
def consulta_actual(inicio: datetime, fin: datetime):
    """La que usa el sistema, tomada de app/services/informes.py."""
    ventas = informes._ventas_del_periodo(inicio, fin, None)
    return select(ventas).order_by(ventas.c.id)


def consulta_anterior(inicio: datetime, fin: datetime):
    """La misma, con el período solo afuera: agrupa los renglones de toda la historia."""
    renglones = (
        select(
            DetalleVenta.venta_id,
            func.sum(DetalleVenta.cantidad).label("unidades"),
            func.sum(DetalleVenta.costo_unitario * DetalleVenta.cantidad).label("costo"),
        )
        .group_by(DetalleVenta.venta_id)
        .subquery()
    )
    return (
        select(
            Venta.id,
            Venta.fecha,
            Venta.estado,
            Venta.metodo_pago,
            Venta.usuario_id,
            Venta.total.label("importe"),
            Venta.descuento,
            renglones.c.unidades,
            renglones.c.costo,
        )
        .join(renglones, renglones.c.venta_id == Venta.id)
        .where(Venta.fecha >= inicio, Venta.fecha < fin)
        .order_by(Venta.id)
    )


def cronometrar(conexion: Connection, consulta) -> tuple[float, list[tuple]]:
    inicio = time.perf_counter()
    filas = conexion.execute(consulta).all()
    return (time.perf_counter() - inicio) * 1000, [tuple(f) for f in filas]


def comparar(conexion: Connection, dias: int, repeticiones: int) -> dict[str, list[float]]:
    limites = stock.rango_utc(ULTIMO_DIA - timedelta(days=dias - 1), ULTIMO_DIA, ZONA)
    consultas = {"antes": consulta_anterior(*limites), "después": consulta_actual(*limites)}
    # Primera vuelta sin cronometrar: deja los datos en memoria y compara los resultados.
    antes, despues = (cronometrar(conexion, c)[1] for c in consultas.values())
    if not antes or antes != despues:
        raise SystemExit(
            f"Las dos consultas no devuelven lo mismo en {dias} días. No hay medición."
        )
    print(f"  {dias} días: {len(antes)} ventas, resultados idénticos")
    tiempos: dict[str, list[float]] = {nombre: [] for nombre in consultas}
    for _ in range(repeticiones):  # intercaladas: lo que frene al equipo afecta a las dos
        for nombre, consulta in consultas.items():
            tiempos[nombre].append(cronometrar(conexion, consulta)[0])
    return tiempos


# ------------------------------------------------------------------ informe
def _equipo() -> str:
    procesador = platform.processor()
    if sys.platform == "win32":
        import winreg

        clave = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, clave) as k:
            procesador = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    return f"{procesador} · {os.cpu_count()} hilos · {platform.system()} {platform.release()}"


def _fila(dias: int, nombre: str, t: list[float]) -> str:
    q1, mediana, q3 = statistics.quantiles(t, n=4, method="inclusive")
    return (
        f"{dias:>7} | {nombre:<8} | {mediana:>9.1f} | {q1:>8.1f} – {q3:<8.1f} "
        f"| {min(t):>8.1f} – {max(t):<8.1f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Mide el informe de ventas en una base temporal.")
    parser.add_argument("--ventas", type=int, default=60_000)
    parser.add_argument("--repeticiones", type=int, default=15)
    opciones = parser.parse_args()
    if opciones.ventas < 30 * VENTAS_POR_DIA or opciones.repeticiones < 3:
        parser.error(f"Se necesitan al menos {30 * VENTAS_POR_DIA} ventas y 3 repeticiones.")

    load_env_file(resolve_instance_path())
    if not os.environ.get("STOCK_TEST_DB_USER"):
        raise SystemExit("Falta la cuenta de pruebas (devtools/cuenta_tests.sql.template).")

    servidor = create_engine(url_pruebas(), isolation_level="AUTOCOMMIT")
    nombre = crear_base(servidor)
    print(f"Base temporal: {nombre}")
    try:
        url = url_pruebas(nombre)
        migrar(url)
        motor = create_engine(url, connect_args=engine_options()["connect_args"])
        try:
            with motor.connect() as conexion:
                print(f"Cargando {opciones.ventas} ventas ficticias...")
                cargar(conexion, opciones.ventas)
                version, memoria = conexion.execute(
                    text("SELECT VERSION(), @@innodb_buffer_pool_size DIV 1048576")
                ).one()
                resultados = {d: comparar(conexion, d, opciones.repeticiones) for d in (1, 30)}
        finally:
            motor.dispose()
    finally:
        borrar_base(servidor, nombre)
        servidor.dispose()
        print("Base temporal borrada.")

    print(f"\nMySQL {version} · buffer pool de {memoria} MB\n{_equipo()}")
    print(f"{opciones.repeticiones} repeticiones por consulta, en milisegundos\n")
    print("Período | Consulta |   Mediana |  Mitad central     | Mínimo – máximo")
    for dias, tiempos in resultados.items():
        for nombre_consulta, t in tiempos.items():
            print(_fila(dias, nombre_consulta, t))


if __name__ == "__main__":
    main()

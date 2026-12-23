"""Lectura y escritura segura de planillas (CSV y Excel .xlsx).

Escritura (exportaciones):
- Protección contra inyección de fórmulas (CSV/Excel injection): todo texto que empiece
  con ``= + - @``, tabulador o retorno de carro (y sus variantes de ancho completo) se
  antepone con ``'``. En Excel, además, cada texto se guarda con tipo "texto": nunca como
  fórmula. Los números se escriben como números.
- CSV en UTF-8 con BOM (Excel muestra bien acentos y ñ).

Lectura (importaciones):
- Solo la primera hoja de un .xlsx; de las fórmulas se toma el valor calculado guardado,
  nunca se evalúan. openpyxl usa defusedxml (sin entidades XML externas).
- Límites contra archivos comprimidos maliciosos y de cantidad de filas.
"""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from app import marca
from app.errors import ValidacionError

PREFIJOS_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")
MAX_FILAS_IMPORTACION = 5000
MAX_DESCOMPRIMIDO = 50 * 1024 * 1024
MAX_ENTRADAS_ZIP = 2000
FORMATO_DINERO = "#,##0.00"


def neutralizar(valor: str) -> str:
    """Evita que una planilla interprete el texto como fórmula."""
    return "'" + valor if valor.startswith(PREFIJOS_PELIGROSOS) else valor


@dataclass(frozen=True)
class Columna:
    clave: str
    titulo: str
    dinero: bool = False


# ------------------------------------------------------------------ escritura
def _valor_csv(valor: Any) -> Any:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    if isinstance(valor, Decimal):
        return format(valor, "f")
    if isinstance(valor, (int, float)):
        return valor
    return neutralizar(str(valor))


def a_csv(columnas: list[Columna], filas: list[dict], *, separador: str = ",") -> bytes:
    salida = io.StringIO()
    escritor = csv.writer(
        salida, delimiter=separador, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n"
    )
    escritor.writerow([neutralizar(c.titulo) for c in columnas])
    for fila in filas:
        escritor.writerow([_valor_csv(fila.get(c.clave)) for c in columnas])
    return ("﻿" + salida.getvalue()).encode("utf-8")


def _celda(hoja, valor: Any, *, dinero: bool = False, negrita: bool = False) -> WriteOnlyCell:
    if isinstance(valor, bool):
        valor = "sí" if valor else "no"
    if isinstance(valor, (str, date, datetime)) and not isinstance(valor, (int, float, Decimal)):
        celda = WriteOnlyCell(hoja, value=None)
        celda.value = neutralizar(str(valor))
        celda.data_type = "s"  # SIEMPRE texto: nunca fórmula
    else:
        celda = WriteOnlyCell(hoja, value=valor)
        if dinero and valor is not None:
            celda.number_format = FORMATO_DINERO
    if negrita:
        celda.font = Font(bold=True)
    return celda


def a_xlsx(
    columnas: list[Columna], filas: list[dict], *, titulo_hoja: str, hojas_extra: dict | None = None
) -> bytes:
    libro = Workbook(write_only=True)
    libro.properties.creator = marca.NOMBRE
    hoja = libro.create_sheet(titulo_hoja[:31])
    hoja.append([_celda(hoja, c.titulo, negrita=True) for c in columnas])
    for fila in filas:
        hoja.append([_celda(hoja, fila.get(c.clave), dinero=c.dinero) for c in columnas])
    for nombre, lineas in (hojas_extra or {}).items():
        extra = libro.create_sheet(nombre[:31])
        for linea in lineas:
            extra.append([_celda(extra, v) for v in linea])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ------------------------------------------------------------------ lectura
@dataclass
class TablaLeida:
    encabezados: list[str]
    filas: list[tuple[int, list[Any]]]  # (número de fila en la planilla, valores)


def _error_archivo(mensaje: str) -> ValidacionError:
    return ValidacionError(
        mensaje, code="archivo_invalido", details={"campos": {"archivo": [mensaje]}}
    )


def _normalizar_celda(valor: Any) -> Any:
    if isinstance(valor, str):
        valor = valor.strip()
        return valor or None
    if isinstance(valor, datetime):
        return valor.isoformat(sep=" ")
    if isinstance(valor, date):
        return valor.isoformat()
    return valor


def _verificar_zip(contenido: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as archivo:
            entradas = archivo.infolist()
            if len(entradas) > MAX_ENTRADAS_ZIP:
                raise _error_archivo("El archivo Excel tiene una estructura inválida.")
            if sum(e.file_size for e in entradas) > MAX_DESCOMPRIMIDO:
                raise _error_archivo("El archivo Excel es demasiado grande una vez descomprimido.")
    except zipfile.BadZipFile:
        raise _error_archivo("El archivo no es un Excel (.xlsx) válido.") from None


def _leer_xlsx(contenido: bytes) -> list[tuple[int, list[Any]]]:
    _verificar_zip(contenido)
    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - cualquier fallo de parseo es un archivo inválido
        raise _error_archivo("No se pudo leer el archivo Excel.") from None
    try:
        hoja = libro.worksheets[0]
        filas = []
        for numero, valores in enumerate(hoja.iter_rows(values_only=True), start=1):
            filas.append((numero, [_normalizar_celda(v) for v in valores]))
            if len(filas) > MAX_FILAS_IMPORTACION + 50:
                break
        return filas
    finally:
        libro.close()


def _leer_csv(contenido: bytes) -> list[tuple[int, list[Any]]]:
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            texto = contenido.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodifica casi todo
        raise _error_archivo("No se pudo leer el archivo CSV (codificación desconocida).")
    if "\x00" in texto:
        raise _error_archivo("El archivo CSV contiene caracteres inválidos.")
    primera = texto.split("\n", 1)[0]
    separador = max((";", ",", "\t"), key=primera.count)
    lector = csv.reader(io.StringIO(texto), delimiter=separador)
    filas = []
    for numero, valores in enumerate(lector, start=1):
        filas.append((numero, [_normalizar_celda(v) for v in valores]))
        if len(filas) > MAX_FILAS_IMPORTACION + 50:
            break
    return filas


def leer(contenido: bytes, nombre_archivo: str) -> TablaLeida:
    extension = nombre_archivo.lower().rsplit(".", 1)[-1] if "." in nombre_archivo else ""
    if extension == "xlsx":
        filas = _leer_xlsx(contenido)
    elif extension == "csv":
        filas = _leer_csv(contenido)
    else:
        raise _error_archivo("Formato no admitido: usá .xlsx o .csv.")

    no_vacias = [(n, v) for n, v in filas if any(x not in (None, "") for x in v)]
    if not no_vacias:
        raise _error_archivo("El archivo está vacío.")
    numero_encabezado, encabezados = no_vacias[0]
    datos = no_vacias[1:]
    if len(datos) > MAX_FILAS_IMPORTACION:
        raise _error_archivo(f"El archivo supera el máximo de {MAX_FILAS_IMPORTACION} filas.")
    if not datos:
        raise _error_archivo("El archivo no tiene filas de datos debajo de los encabezados.")
    ancho = len(encabezados)
    for numero, valores in datos:
        if any(v not in (None, "") for v in valores[ancho:]):
            raise _error_archivo(f"La fila {numero} tiene datos en columnas sin encabezado.")
    return TablaLeida(
        encabezados=["" if e is None else str(e) for e in encabezados],
        filas=[(n, (list(v) + [None] * ancho)[:ancho]) for n, v in datos if n > numero_encabezado],
    )

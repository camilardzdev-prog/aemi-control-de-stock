"""Imágenes de productos y logo del negocio: validación real, re-codificación y guardado.

Seguridad:
- Se aceptan solo JPEG, PNG y WEBP, verificados por su contenido (firma + decodificación
  completa con Pillow), nunca por la extensión ni por el Content-Type que envía el cliente.
- La imagen se RE-CODIFICA a WEBP: se descartan metadatos (EXIF con ubicación GPS,
  datos de la cámara) y cualquier contenido ajeno incrustado (archivos "políglotas").
- SVG no se acepta (puede contener scripts).
- Límite de píxeles contra "bombas de descompresión"; se reduce a 1600 px de lado.
- Se guardan en instance/uploads/<carpeta>/ con nombre aleatorio (no adivinable) y se
  sirven solo a usuarios con sesión (ver api/v1/archivos.py).
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import warnings
from io import BytesIO
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError

from app.errors import AppError, NoEncontradoError, ValidacionError

FORMATOS = frozenset({"JPEG", "PNG", "WEBP"})
CARPETAS = frozenset({"productos", "negocio"})
LADO_MAXIMO = 1600
LADO_LOGO = 512
PIXELES_MAXIMOS = 40_000_000
CALIDAD_WEBP = 85
_NOMBRE = re.compile(r"^[0-9a-f]{32}\.webp$")

_FIRMAS = (
    (b"\xff\xd8\xff", "JPEG"),
    (b"\x89PNG\r\n\x1a\n", "PNG"),
)


class ArchivoDemasiadoGrandeError(AppError):
    status = 413
    code = "archivo_demasiado_grande"
    message = "El archivo supera el tamaño máximo permitido."


def _firma_valida(datos: bytes) -> bool:
    if any(datos.startswith(firma) for firma, _ in _FIRMAS):
        return True
    return datos[:4] == b"RIFF" and datos[8:12] == b"WEBP"


def _invalida(mensaje: str = "El archivo no es una imagen JPEG, PNG o WEBP válida."):
    return ValidacionError(
        mensaje, code="imagen_invalida", details={"campos": {"imagen": [mensaje]}}
    )


def procesar(datos: bytes, *, lado: int = LADO_MAXIMO) -> bytes:
    """Valida y re-codifica a WEBP de hasta ``lado`` píxeles. Devuelve los bytes a guardar."""
    limite = current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    if len(datos) > limite:
        raise ArchivoDemasiadoGrandeError(
            f"La imagen supera {current_app.config['MAX_UPLOAD_MB']} MB."
        )
    if len(datos) < 16 or not _firma_valida(datos):
        raise _invalida()

    Image.MAX_IMAGE_PIXELS = PIXELES_MAXIMOS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(datos)) as prueba:
                if prueba.format not in FORMATOS:
                    raise _invalida()
                prueba.verify()  # estructura del archivo
            with Image.open(BytesIO(datos)) as imagen:
                imagen.load()  # decodificación completa (detecta datos truncados/corruptos)
                imagen = ImageOps.exif_transpose(imagen)
                imagen = imagen.convert("RGBA" if imagen.mode in ("RGBA", "LA", "P") else "RGB")
                imagen.thumbnail((lado, lado))
                salida = BytesIO()
                imagen.save(salida, "WEBP", quality=CALIDAD_WEBP, method=4)  # sin EXIF
                return salida.getvalue()
    except ValidacionError:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        ValueError,
    ):
        raise _invalida() from None


def _ruta_carpeta(nombre: str) -> Path:
    if nombre not in CARPETAS:
        raise ValueError(f"Carpeta de imágenes desconocida: {nombre}")
    carpeta = Path(current_app.instance_path) / "uploads" / nombre
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def guardar(contenido: bytes, carpeta: str = "productos") -> str:
    """Escribe el archivo de forma atómica y devuelve su nombre relativo."""
    nombre = f"{secrets.token_hex(16)}.webp"
    destino = _ruta_carpeta(carpeta) / nombre
    temporal = destino.with_suffix(".tmp")
    temporal.write_bytes(contenido)
    os.replace(temporal, destino)
    return f"{carpeta}/{nombre}"


def ruta_segura(nombre: str, carpeta: str = "productos") -> Path:
    """Ruta absoluta de una imagen existente; 404 ante cualquier nombre no válido."""
    if not _NOMBRE.fullmatch(nombre or ""):
        raise NoEncontradoError()
    base = _ruta_carpeta(carpeta).resolve()
    ruta = (base / nombre).resolve()
    if ruta.parent != base or not ruta.is_file():
        raise NoEncontradoError()
    return ruta


def eliminar(relativo: str | None) -> bool:
    """Borra un archivo ya desvinculado de la base. Nunca hace fallar la operación:
    si el archivo está en uso (p. ej. en Windows mientras se descarga), queda huérfano
    y se informa en el log; no afecta datos ni seguridad (no está referenciado)."""
    carpeta, _, nombre = (relativo or "").partition("/")
    if carpeta not in CARPETAS:
        return False
    with contextlib.suppress(NoEncontradoError):
        try:
            ruta_segura(nombre, carpeta).unlink(missing_ok=True)
            return True
        except OSError as exc:
            current_app.logger.warning(
                "No se pudo borrar la imagen reemplazada %s (%s)", relativo, exc.__class__.__name__
            )
    return False


def url_publica(relativo: str | None) -> str | None:
    if not relativo:
        return None
    return f"/api/v1/archivos/{relativo}"

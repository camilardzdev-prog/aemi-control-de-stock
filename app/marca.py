"""Nombre visible del producto. Para cambiarlo en todo el sistema alcanza con este archivo.

Los identificadores técnicos (base de datos, comando ``flask stock``, tareas programadas)
no dependen de la marca: cambiarlos rompería instalaciones existentes.
"""

from __future__ import annotations

NOMBRE_CORTO = "Aemi"
RUBRO = "Control de Stock"
NOMBRE = f"{NOMBRE_CORTO} {RUBRO}"
PREFIJO_ARCHIVOS = "aemi"

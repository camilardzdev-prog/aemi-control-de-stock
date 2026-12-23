"""Punto de entrada WSGI.

    python wsgi.py

Sirve con Waitress en un solo proceso (el límite de intentos se guarda en memoria). Fuera de
la red local va detrás de un proxy con HTTPS: ver docs/SERVICIO.md.
"""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    from waitress import serve

    serve(
        app,
        host=os.environ.get("STOCK_HOST", "127.0.0.1"),
        port=int(os.environ.get("STOCK_PORT", "8000")),
        ident=None,  # no anunciar el servidor en el header Server
    )

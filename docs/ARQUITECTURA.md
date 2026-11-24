# Arquitectura

## Capas

```
Navegador (HTML + CSS + JS vanilla, módulos ES)
  │  fetch JSON · cookie de sesión HttpOnly · header X-CSRFToken
  ▼
Flask
  ├─ pages/      armazones HTML (Jinja solo para layout)
  ├─ api/v1/     REST JSON, sin lógica de negocio
  ├─ services/   reglas de negocio y transacciones
  ├─ models/     SQLAlchemy 2.x (mapeo del esquema MySQL)
  └─ security/   headers, autenticación, permisos
  ▼
MySQL 8 (InnoDB, utf8mb4, READ COMMITTED + bloqueos explícitos)
```

## Modelo de instalación

Una instalación por negocio, con su propia base MySQL y su propia carpeta `instance/`.
No hay datos compartidos entre instalaciones.

| Carpeta | Se entrega | Contenido |
|---|:-:|---|
| `app/`, `migrations/`, `sql/`, `docs/` | Sí | Producto |
| `instance/` | **No** | `.env`, imágenes, respaldos, logs del negocio |
| `tests/`, `devtools/`, `scripts/` | **No** | Herramientas del desarrollador |

Lo que se entrega está definido por una **lista blanca** (`scripts/release_manifest.txt`) y
se valida con `python scripts/release_check.py`: sin emails reales, rutas personales,
credenciales ni volcados de base de datos.

## Configuración

Solo por variables de entorno. `instance/.env` se carga sin pisar variables del sistema.
En `APP_ENV=production` la aplicación **no arranca** si:

- `DEBUG=1`;
- `SECRET_KEY` falta, es corta (< 32) o es un valor de ejemplo;
- la conexión usa el usuario `root` de MySQL.

Cada conexión a MySQL fija `time_zone='+00:00'` (todo se guarda en UTC) y `sql_mode`
estricto (MySQL rechaza datos inválidos en vez de truncarlos).

## Errores

Formato único para la API:

```json
{"error": {"code": "validacion", "message": "…", "details": {…}, "request_id": "…"}}
```

Las excepciones no controladas devuelven `error_interno` sin detalles; el detalle queda en
`instance/logs/app.log`, vinculado por el mismo `request_id` (también en el header `X-Request-ID`).

## Headers de seguridad

CSP sin scripts/estilos inline ni terceros, `X-Frame-Options: DENY`, `nosniff`,
`Referrer-Policy: same-origin`, `X-Robots-Tag: noindex`, `Cache-Control: no-store` en API y
páginas, y HSTS en producción bajo HTTPS.

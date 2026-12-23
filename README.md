# AEMICODE Stock

Sistema web **privado** de control de stock e inventario para pequeños y medianos negocios.
Panel administrativo interno: no es una tienda online ni tiene catálogo público.

- Backend: Python 3.12 + Flask, API REST JSON.
- Base de datos: MySQL 8 (InnoDB, transacciones, triggers de inmutabilidad).
- Frontend: HTML5, CSS3 y JavaScript vanilla (módulos ES).

## Documentación

| Documento | Contenido |
|---|---|
| [docs/ENTREGA.md](docs/ENTREGA.md) | Qué incluye la entrega, qué pone el negocio y lista de control |
| [docs/INSTALACION.md](docs/INSTALACION.md) | Instalación desde cero en el equipo del negocio |
| [docs/SERVICIO.md](docs/SERVICIO.md) | Arranque automático, tareas programadas y HTTPS |
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Estructura, capas y reglas de integridad |
| [docs/ACTUALIZACION.md](docs/ACTUALIZACION.md) | Actualizar a una versión nueva y volver atrás |
| [docs/BACKUPS.md](docs/BACKUPS.md) | Respaldos, restauración y retención |
| [docs/PERMISOS.md](docs/PERMISOS.md) | Roles, permisos y sesiones |
| [docs/API.md](docs/API.md) | Convenciones y endpoints de la API |

## Datos de cada instalación

Todo lo propio de una instalación vive en `instance/` (configuración `.env`, imágenes,
respaldos y logs). Esa carpeta **no forma parte del producto**: no se versiona ni se
incluye en los paquetes de entrega, y pertenece exclusivamente al negocio que opera el sistema.

## Respaldos verificados antes de su publicación

El volcado se escribe en una carpeta temporal del mismo volumen. Se leen bloques de hasta 64 KiB para comprobar por nombre todas las tablas de los modelos, alembic_version con su versión y todos los triggers (nombre, tabla, momento y evento), rechazar duplicados y verificar el cierre de mysqldump. Solo después aparece el SQL definitivo, con un identificador por ejecución. Una interrupción controlada descarta el archivo parcial.

Prueba local con `python -m pytest tests/unit/test_respaldo.py`. Simula un volcado completo, otro truncado, uno sin tablas, sin triggers o sin versión, y un error de escritura. Para validar la recuperación real sigue siendo necesario restaurar en una base aislada según docs/BACKUPS.md.

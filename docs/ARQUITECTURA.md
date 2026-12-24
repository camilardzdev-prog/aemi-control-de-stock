# Arquitectura

## Capas

```mermaid
flowchart TD
    N["Navegador<br/>HTML, CSS y módulos ES"] -->|"JSON, sesión y CSRF"| A["API REST<br/>valida entrada y permisos"]
    A --> S["Servicios<br/>reglas y transacciones"]
    S --> M[("MySQL 8<br/>restricciones y triggers")]
    T["Tareas programadas<br/>flask stock"] --> S
    S --> C["Correo SMTP<br/>avisos y resumen"]
    M --> R["Respaldo verificado"]
```

La API no contiene reglas de negocio y los servicios no conocen HTTP. Así, una venta desde la
pantalla y una tarea programada pasan por el mismo código.

```
app/
  api/v1/      endpoints REST: validan la entrada y llaman a los servicios
  services/    reglas de negocio y transacciones
  models/      tablas (SQLAlchemy)
  schemas/     validación de datos (Marshmallow)
  security/    sesiones, permisos y headers
  templates/   páginas HTML
  static/js/   core/ (compartido) y pages/ (una por pantalla)
migrations/    esquema versionado (Alembic)
sql/           permisos de cada cuenta de MySQL
tareas/        tareas programadas para Windows y Linux
tests/         unit/, mysql/ y js/
```

## Tecnologías

### Servidor y datos

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **Python 3.12** | Toda la lógica del servidor | `Decimal` calcula importes sin errores de coma flotante | [precision.py](../app/precision.py) |
| **Flask 3.1** | API REST y páginas | Las rutas quedan cortas: validan y llaman a un servicio | [ventas.py](../app/api/v1/ventas.py) |
| **MySQL 8** | Datos, restricciones y triggers | Protege el historial de stock aunque falle la aplicación | [0001_esquema_inicial.py](../migrations/versions/0001_esquema_inicial.py) |
| **SQLAlchemy 2.1** | Consultas, transacciones y bloqueos | Una venta se guarda completa o no se guarda | [transacciones.py](../app/services/transacciones.py) |
| **Alembic 1.20** | Cambios del esquema | La base se actualiza por pasos versionados | [0003_operativa_mayorista.py](../migrations/versions/0003_operativa_mayorista.py) |
| **Marshmallow 4.4** | Validación de cada solicitud | Rechaza datos inválidos antes de llegar a las reglas | [operaciones.py](../app/schemas/operaciones.py) |
| **Flask-Login, Flask-WTF, Flask-Limiter y Argon2** | Sesiones, CSRF, límite de intentos y contraseñas | Cubren el acceso con componentes conocidos | [auth.py](../app/security/auth.py) |
| **openpyxl y Pillow** | Planillas, fotos y logos | Los archivos subidos se validan antes de guardarse | [imagenes.py](../app/services/imagenes.py) |
| **Waitress 3** | Servidor web | Funciona igual en Windows y Linux | [wsgi.py](../wsgi.py) |

### Pantallas

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **JavaScript con módulos ES** | Pantallas, carrito y gráficos, sin framework | No hay que compilar nada para instalarlo | [intenciones.js](../app/static/js/core/intenciones.js) |
| **HTML con Jinja** | Estructura de cada página | El menú se arma según los permisos | [layout.html](../app/templates/layout.html) |
| **CSS con variables** | Modo claro y oscuro, escritorio y celular | El tema cambia sin duplicar estilos | [tokens.css](../app/static/css/tokens.css) |

### Calidad

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **pytest 9** | Pruebas de reglas, API y base | Las de `tests/mysql` usan un MySQL real | [test_reintentos_db.py](../tests/mysql/test_reintentos_db.py) |
| **Playwright** | Recorridos en un navegador | Simula cortes de red y pantallas de celular | [sistema.e2e.mjs](../tests/js/sistema.e2e.mjs) |
| **Ruff** | Estilo y errores comunes | Un solo formato en todo el código Python | [pyproject.toml](../pyproject.toml) |
| **GitHub Actions** | Estilo y pruebas en cada cambio | Avisa si un cambio rompe algo | [pruebas.yml](../.github/workflows/pruebas.yml) |

Las versiones exactas, con su hash, están en [requirements.lock](../requirements.lock).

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

## Interfaz y archivos estáticos

- **Estáticos versionados** (`app/estaticos.py`): las plantillas usan `estatico('js/...')`,
  que genera `/static/v/<version>/...`. La versión es un resumen del contenido de toda la
  carpeta `static`, así que cambia sola con cada actualización. Esas URL se guardan un año
  en el navegador (`Cache-Control: public, max-age=31536000, immutable`); los módulos JS
  se importan con rutas relativas y heredan la versión. Una versión que no es la actual se
  sirve sin caché larga. En desarrollo (`APP_ENV=development`) la versión se recalcula en
  cada página. Si delante hay un servidor web (proxy) que sirve `/static/` por su cuenta,
  debe reenviar `/static/v/` a la aplicación o quitar ese prefijo y la versión.
- **Carga de datos** (`static/js/core/carga.js`): cada zona que se llena con la API cancela
  la consulta anterior (AbortController), conserva el contenido previo atenuado mientras
  espera y muestra estados uniformes de "Cargando…", vacío y error con "Reintentar",
  que recupera juntas todas las zonas que fallaron.
- **Actualizaciones parciales**: el carrito de ventas y los ítems de un movimiento cambian
  de a una fila (`tablaViva`); una venta anulada se reemplaza en su fila sin recargar.
- **Espera al tipear** (`esperar` en `core/ui.js`): los filtros de texto consultan 300 ms
  después de la última tecla; Enter consulta en el momento.
- **Caché de categorías** (`core/cache.js`): en `sessionStorage` por 5 minutos, se borra al
  iniciar o cerrar sesión. Solo guarda id y nombre.

## Operativa mayorista (esquema 0003)

- **Una sola fuente de precio** (`services/precios.py`): ventas, pedidos y la cotización del
  carrito usan `cotizar`. Precio = escala de la lista aplicable con mayor cantidad mínima que
  no supere la cantidad, o el precio base. Lista aplicable: la del cliente (o una elegida a
  mano con `precios.editar`). El navegador solo muestra lo que el servidor cotiza y envía
  `total_esperado` para detectar cambios.
- **Presentaciones (bultos)**: factor entero (2 a 100 000). El stock y los movimientos siguen
  en unidades base; los detalles guardan presentación, cantidad de bultos y factor del
  momento, con un CHECK `cantidad = cantidad_presentacion × factor`. Costos y precios siempre
  por unidad base: no hay divisiones ni redondeos.
- **Pedidos y reservas** (`services/pedidos.py`, `services/reservas.py`): un pedido nunca
  mueve stock. La reserva es un cálculo (stock − unidades de pedidos reservados) que validan
  las ventas y las nuevas reservas con las variantes bloqueadas (`FOR UPDATE`). Convertir
  crea una venta normal y valida el stock en ese momento.
- **Cuenta corriente** (`services/cuentas.py`): debe = ventas confirmadas a cuenta
  corriente; haber = cobros confirmados, imputados a ventas (las más antiguas primero por
  defecto). Cobros e imputaciones son inmutables; un cobro solo se anula.
- **Bloqueos**: pedido → variantes → cliente → ventas/cobros → secuencia. Ventas, conversiones,
  cobros y sus anulaciones respetan ese orden (cada una salta lo que no usa); así no se forman
  ciclos entre ellas. Queda el reintento ante 1213 para lo imprevisto.
- **Políticas comerciales** (`services/politicas.py`): tope de descuento y liberación de
  reservas vencidas, en `configuracion`. Sin un tope definido, solo descuenta el administrador.
- **Ajustes por debajo de lo reservado**: se permiten (reflejan lo que hay físicamente); la
  respuesta trae `reservas_comprometidas` y la pantalla lo advierte.
- **Análisis** (`services/analisis.py`): reutiliza `services/informes`. Gráficos SVG/HTML
  propios en `static/js/core/graficos.js`, sin librerías externas: compatibles con la CSP,
  con tabla de datos accesible y sin animaciones si el sistema pide reducir el movimiento.
  Los valores exactos se consultan con mouse, toque o flechas del teclado. Un dato que no
  existe corta la línea: no se dibuja como cero.
- **Apariencia** (`static/js/apariencia.js`): el tema y el menú contraído se guardan en
  `localStorage` y se aplican en `<html>` antes de dibujar la página, sin destello. Los colores
  y los tamaños de texto son variables de `static/css/tokens.css`; el modo claro solo redefine
  los colores.
- **Logo del negocio**: la ruta va en la clave `negocio` de `configuracion` y el archivo en
  `instance/uploads/negocio`. No aparece en el login (es público) ni en los correos, porque
  exigiría adjuntarlo o enlazarlo.
- **Navegación en celular**: la barra inferior muestra las primeras cuatro pantallas de
  `ACCESOS_CELULAR` (`pages/routes.py`) que el rol tiene permitidas. Es solo un atajo: el
  permiso lo sigue controlando cada ruta.

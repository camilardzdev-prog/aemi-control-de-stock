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
  reservas vencidas, en `configuracion`. Sin configurar, no cambian nada.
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

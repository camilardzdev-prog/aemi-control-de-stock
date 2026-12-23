# Aemi Control de Stock

Sistema web privado de control de stock, ventas y cuentas corrientes para comercios pequeños
y medianos. Se instala en el equipo del negocio: cada instalación tiene su propia base de
datos. No es una tienda online ni tiene catálogo público.

**Python 3.12 · Flask · SQLAlchemy 2 · MySQL 8 · JavaScript (módulos ES, sin framework)**

![Pantallas de escritorio](docs/capturas/resumen-escritorio.png)

Las capturas usan datos ficticios. También hay de [celular](docs/capturas/resumen-celular.png)
y del modo claro, en [escritorio](docs/capturas/claro-resumen-escritorio.png) y
[celular](docs/capturas/claro-resumen-celular.png).

## Qué resuelve

- **Stock confiable:** cada unidad entra o sale con un movimiento que no se puede editar. El
  stock siempre es la suma de esos movimientos.
- **Venta al público y mayorista:** listas de precios por cantidad, bultos, pedidos con
  reserva y cuenta corriente con límite de crédito.
- **Control por rol:** cinco roles; los costos y márgenes solo los ve quien tiene permiso.
- **Decisiones:** alertas de stock bajo, reposición por proveedor, ventas, márgenes y
  exportación a Excel o CSV.

La [presentación](docs/PRESENTACION.md) muestra cómo se usa y explica las decisiones técnicas.

## Problemas resueltos

[Cuatro casos](docs/CASOS.md) con su causa, la solución, cómo se comprobó y una referencia
pública. Se leen en unos minutos:

1. Reintentar una venta después de un corte podía duplicarla.
2. Vender, cobrar y anular a la vez se bloqueaban entre sí.
3. El informe de un día recorría toda la historia: de 206 a 2 ms.
4. Un respaldo sin los triggers que mueven el stock se daba por bueno.

## Lo técnico, en breve

- Triggers y `CHECK` de MySQL protegen el historial aunque falle la aplicación.
- Las escrituras aceptan una clave de idempotencia: reintentar una venta no la duplica.
- Importes con `Decimal` y `DECIMAL`, sin punto flotante.
- Tres cuentas de MySQL con permisos mínimos: aplicación, migraciones y respaldos.
- CSP estricta, CSRF, Argon2id, límite de intentos y revocación de sesiones.

Más detalle en [ARQUITECTURA](docs/ARQUITECTURA.md), [API](docs/API.md) y
[PERMISOS](docs/PERMISOS.md).

## Estructura

```
app/
  api/v1/      endpoints REST: validan la entrada y llaman a los servicios
  services/    reglas de negocio y transacciones
  models/      tablas (SQLAlchemy)
  schemas/     validación de datos (Marshmallow)
  security/    sesiones, permisos y headers
  static/js/   core/ (compartido) y pages/ (una por pantalla)
migrations/    esquema versionado (Alembic)
sql/           permisos de cada cuenta de MySQL
tareas/        tareas programadas para Windows y Linux
tests/         unit/, mysql/ y js/
```

## Instalación

La guía completa está en [docs/INSTALACION.md](docs/INSTALACION.md). Después:
[SERVICIO](docs/SERVICIO.md) (arranque y tareas), [BACKUPS](docs/BACKUPS.md),
[ACTUALIZACION](docs/ACTUALIZACION.md) y [ENTREGA](docs/ENTREGA.md).

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Las pruebas de `tests/mysql` crean bases temporales `aemicode_stock_test_*` y las borran al
terminar. Necesitan una cuenta limitada a ese prefijo
(`devtools/cuenta_tests.sql.template`) y las variables `STOCK_TEST_DB_USER` y
`STOCK_TEST_DB_PASSWORD`; sin ellas se omiten. Las de navegador se activan con
`PLAYWRIGHT_CORE` y usan Edge.

## Limitaciones

- No emite factura electrónica ni se integra con medios de pago.
- Una instalación atiende a un solo negocio y no maneja varios depósitos.
- El servidor corre en un solo proceso, porque el límite de intentos se guarda en memoria.
- Para usarlo fuera de la red local hace falta un proxy con HTTPS.

## Licencia

Ver [LICENSE](LICENSE). Todos los derechos reservados.

---

**In English.** Private inventory, sales and customer-credit system for small businesses.
Flask REST API, MySQL 8 and framework-free JavaScript. Stock is an append-only ledger
enforced by database triggers; writes are idempotent; money is exact decimal; each database
account has least privilege. The test suite runs against a real MySQL server.

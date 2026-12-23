# Aemi Control de Stock

Sistema web de stock, ventas y cuentas corrientes para comercios pequeños y medianos. Se instala
en el equipo del negocio, con su propia base de datos. No es una tienda online.

> **Proyecto de referencia.** Este repositorio es parte de un portafolio: muestra cómo se diseñó
> el sistema y cómo se resolvieron problemas técnicos concretos. Los datos, negocios y capturas
> son ficticios, y todavía no se usa en un negocio real. El código se puede leer para evaluarlo;
> usarlo requiere autorización ([LICENSE](LICENSE)).

![Pantallas de escritorio](docs/capturas/resumen-escritorio.png)

Más capturas: [celular](docs/capturas/resumen-celular.png) y modo claro en
[escritorio](docs/capturas/claro-resumen-escritorio.png) y
[celular](docs/capturas/claro-resumen-celular.png).

**Contenido:** [Qué resuelve](#qué-resuelve) · [Tecnologías](#tecnologías) ·
[Problemas resueltos](#problemas-resueltos) · [Cómo se usa](#cómo-se-usa) ·
[Instalación rápida](#instalación-rápida) · [Pruebas](#pruebas) · [English](#in-english)

## Qué resuelve

- **Stock confiable:** cada unidad entra o sale con un movimiento que no se puede editar. El
  stock siempre es la suma de esos movimientos.
- **Venta al público y mayorista:** listas de precios por cantidad, bultos, pedidos con
  reserva y cuenta corriente con límite de crédito.
- **Control por rol:** los costos y márgenes solo los ve quien tiene permiso.
- **Decisiones:** alertas de stock bajo, reposición por proveedor, ventas, márgenes y
  exportación a Excel o CSV.

## Tecnologías

### Servidor y datos

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **Python 3.12** | Toda la lógica del servidor | `Decimal` calcula importes sin errores de coma flotante | [precision.py](app/precision.py) |
| **Flask 3.1** | API REST y páginas | Las rutas quedan cortas: validan y llaman a un servicio | [ventas.py](app/api/v1/ventas.py) |
| **MySQL 8** | Datos, restricciones y triggers | Protege el historial de stock aunque falle la aplicación | [0001_esquema_inicial.py](migrations/versions/0001_esquema_inicial.py) |
| **SQLAlchemy 2.1** | Consultas, transacciones y bloqueos | Una venta se guarda completa o no se guarda | [transacciones.py](app/services/transacciones.py) |
| **Alembic 1.20** | Cambios del esquema | La base se actualiza por pasos versionados | [0003_operativa_mayorista.py](migrations/versions/0003_operativa_mayorista.py) |
| **Marshmallow 4.4** | Validación de cada solicitud | Rechaza datos inválidos antes de llegar a las reglas | [operaciones.py](app/schemas/operaciones.py) |
| **Flask-Login, Flask-WTF, Flask-Limiter y Argon2** | Sesiones, CSRF, límite de intentos y contraseñas | Cubren el acceso con componentes conocidos | [auth.py](app/security/auth.py) |
| **openpyxl y Pillow** | Planillas, fotos y logos | Los archivos subidos se validan antes de guardarse | [imagenes.py](app/services/imagenes.py) |
| **Waitress 3** | Servidor web | Funciona igual en Windows y Linux | [wsgi.py](wsgi.py) |

### Pantallas

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **JavaScript con módulos ES** | Pantallas, carrito y gráficos, sin framework | No hay que compilar nada para instalarlo | [intenciones.js](app/static/js/core/intenciones.js) |
| **HTML con Jinja** | Estructura de cada página | El menú se arma según los permisos | [layout.html](app/templates/layout.html) |
| **CSS con variables** | Modo claro y oscuro, escritorio y celular | El tema cambia sin duplicar estilos | [tokens.css](app/static/css/tokens.css) |

### Calidad

| Tecnología | Para qué se usa acá | Qué aporta | Ejemplo |
|---|---|---|---|
| **pytest 9** | Pruebas de reglas, API y base | Las de `tests/mysql` usan un MySQL real | [test_reintentos_db.py](tests/mysql/test_reintentos_db.py) |
| **Playwright** | Recorridos en un navegador | Simula cortes de red y pantallas de celular | [sistema.e2e.mjs](tests/js/sistema.e2e.mjs) |
| **Ruff** | Estilo y errores comunes | Un solo formato en todo el código Python | [pyproject.toml](pyproject.toml) |
| **GitHub Actions** | Estilo y pruebas en cada cambio | Avisa si un cambio rompe algo | [pruebas.yml](.github/workflows/pruebas.yml) |

Las versiones exactas, con su hash, están en [requirements.lock](requirements.lock).

## Problemas resueltos

[Cuatro casos](docs/CASOS.md) con su causa, la solución, cómo se comprobó y una referencia
pública. Se leen en unos minutos:

1. Reintentar una venta después de un corte podía duplicarla.
2. Vender, cobrar y anular a la vez se bloqueaban entre sí.
3. El informe de un día recorría toda la historia: de 206 a 2 ms.
4. Un respaldo sin los triggers que mueven el stock se daba por bueno.

## Cómo se usa

1. **Cargar productos** a mano o desde un Excel o CSV, con revisión previa de errores.
2. **Registrar compras:** el stock sube en el momento.
3. **Vender:** se busca o escanea el producto, el servidor calcula el precio y, al confirmar,
   descuenta el stock.
4. **Cobrar** las ventas a crédito desde la ficha del cliente.
5. **Revisar** alertas, informes y márgenes para decidir qué reponer.

| Rol | Qué hace |
|---|---|
| Administrador | Precios, compras, usuarios, configuración y márgenes |
| Empleado | Vende, arma pedidos y recibe mercadería |
| Caja | Vende y registra cobros |
| Depósito | Recibe compras, ajusta stock y hace conteos |
| Auditor | Consulta ventas, movimientos y auditoría, sin ver costos |

La [presentación](docs/PRESENTACION.md) muestra cada tarea y explica las decisiones técnicas. La
matriz completa de permisos está en [PERMISOS](docs/PERMISOS.md).

## Estructura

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

Más detalle en [ARQUITECTURA](docs/ARQUITECTURA.md) y [API](docs/API.md).

## Instalación rápida

Para probarlo en Windows, con autorización de uso, hacen falta Python 3.12 y MySQL 8.4 en el
mismo equipo. Desde la carpeta del proyecto, en PowerShell:

```powershell
# 1. Entorno y dependencias
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock

# 2. Configuración local, con contraseñas al azar
powershell -ExecutionPolicy Bypass -File devtools\crear_env_local.ps1

# 3. Cuentas de MySQL, tablas y permisos (pide la contraseña de root de MySQL)
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso usuarios
.\.venv\Scripts\flask.exe stock migrar
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso grants_app

# 4. Negocio y primer administrador
.\.venv\Scripts\flask.exe stock instalar

# 5. Abrir el sistema en http://127.0.0.1:8000
.\.venv\Scripts\python.exe wsgi.py
```

La verificación del paso 3 avisa que falta instalar y hacer el primer respaldo: es lo esperado.

Para un negocio se sigue la [guía completa](docs/INSTALACION.md), y después
[SERVICIO](docs/SERVICIO.md) (arranque y tareas), [BACKUPS](docs/BACKUPS.md),
[ACTUALIZACION](docs/ACTUALIZACION.md) y [ENTREGA](docs/ENTREGA.md).

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Las pruebas de `tests/mysql` crean bases temporales `aemicode_stock_test_*` y las borran al
terminar. Usan una cuenta limitada a ese prefijo, que crea el paso 3; sin ella se omiten. Las de
navegador se activan con `PLAYWRIGHT_CORE` (la ruta de `playwright-core`) y usan Edge.

## Limitaciones

- No emite factura electrónica ni se integra con medios de pago.
- Una instalación atiende a un solo negocio y no maneja varios depósitos.
- El servidor corre en un solo proceso, porque el límite de intentos se guarda en memoria.
- Para usarlo fuera de la red local hace falta un proxy con HTTPS.

## Licencia

Todos los derechos reservados. Se puede leer el código para evaluarlo; cualquier otro uso
requiere autorización escrita. Ver [LICENSE](LICENSE).

---

## In English

Inventory, sales and customer-credit system for small businesses, installed on their own
computer.

> **Reference project.** This repository is part of a portfolio: it shows how the system was
> designed and how specific technical problems were solved. All data, businesses and screenshots
> are fictitious, and it is not yet used by a real business. You may read the code to evaluate
> it; any other use requires written permission ([LICENSE](LICENSE)).

- **Stack:** Python 3.12, Flask, SQLAlchemy 2, MySQL 8 and framework-free JavaScript.
- **Stock** is an append-only ledger enforced by database triggers.
- **Writes** are idempotent, so retrying a sale does not duplicate it.
- **Money** is exact decimal, never floating point.
- **Security:** least-privilege database accounts, CSRF protection, strict CSP and Argon2id.
- **Tests** run against a real MySQL server and a real browser.

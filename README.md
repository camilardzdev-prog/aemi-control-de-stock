# Aemi Control de Stock

**Español** · [English](README.en.md)

La idea de Aemi surgió al ver cómo se organizan los comercios de mi zona. Quería que al registrar una venta quedara claro cuánto stock salió, quién hizo el movimiento y cuánto quedó pendiente si el cliente compró a cuenta.

Desarrollé el sistema con Python, Flask y MySQL. Se instala en el equipo del negocio y se puede usar desde el celular en la misma red.

[Ver la presentación](https://camilardzdev-prog.github.io/aemi-control-de-stock/) · [Casos técnicos](docs/CASOS.md) · [Instalación](#instalación)

> Es un proyecto de portfolio con datos ficticios. Todavía no se usa en un comercio real. Podés leerlo, instalarlo y probarlo para evaluarlo. Cualquier otro uso requiere [autorización](LICENSE).

![Recorrido de una venta: el stock del producto, la búsqueda, el carrito con el total, la confirmación y el stock actualizado](docs/capturas/venta.gif)

## Qué pasa al confirmar una venta

El servidor calcula el precio según la lista del cliente, la cantidad y la presentación. Si el total cambió desde que se armó el carrito, pide confirmación antes de guardar. Si se corta la conexión después de guardar, podés reintentar con la misma clave y recuperar la venta original.

Cada entrada o salida queda registrada en un movimiento que no se edita ni se borra. Si alguien vende una unidad mientras otra persona hace el conteo físico, el sistema pide volver a contar ese producto antes de ajustar el saldo.

Para las ventas mayoristas también se pueden reservar unidades y fijar un límite de crédito. Los permisos de cada rol determinan quién puede consultar costos y márgenes. En el [recorrido del sistema](docs/PRESENTACION.md) se ven los distintos perfiles.

## Tecnologías

| Parte | Tecnología | Por qué |
|---|---|---|
| Servidor | Python 3.12, Flask, SQLAlchemy | Rutas cortas que llaman a servicios con las reglas y transacciones |
| Datos | MySQL 8, Alembic | Triggers y restricciones protegen el stock aunque falle la aplicación |
| Pantallas | HTML, CSS y JavaScript sin framework | Nada que compilar al instalar y una política de contenido estricta |
| Seguridad | Argon2, CSRF, permisos por rol | Tres cuentas de MySQL, cada una con lo mínimo que necesita |
| Calidad | pytest, Playwright, Ruff, mypy, ESLint | Pruebas contra un MySQL y un navegador reales |

En [ARQUITECTURA](docs/ARQUITECTURA.md) están las capas, las carpetas y un archivo de ejemplo por
tecnología. Los endpoints están en [API](docs/API.md).

## Una consulta que valía la pena revisar

Para mostrar las ventas de un solo día, el informe agrupaba todo el historial. Cambié el orden de la consulta para filtrar primero por fecha. Con 60.000 ventas ficticias en MySQL 8.4, la mediana de 15 ejecuciones pasó de 195 a 1,1 ms.

En [Casos técnicos](docs/CASOS.md) dejé la medición y otros ejemplos, como el orden de los bloqueos al vender y anular, y la verificación de los respaldos mediante una restauración.

## Instalación

Para probarlo en Windows hacen falta Python 3.12 y MySQL 8.4 en el mismo equipo. Desde la carpeta
del proyecto, en PowerShell:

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

La verificación del paso 3 avisa que faltan la instalación y el primer respaldo: es lo esperado. La
[guía completa](docs/INSTALACION.md) incluye Linux y la puesta en marcha de un negocio.

También hay un [instalador para Windows](docs/INSTALADOR.md), que se abre con doble clic. Está probado
en carpetas aisladas; falta probarlo en una computadora limpia.

La [guía para una prueba piloto](docs/PILOTO.md) explica cómo probarlo en un comercio sin dejar su
método actual. Todavía no se hizo ninguna.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
```

- `tests/unit` y `tests/integration` no necesitan base de datos.
- `tests/mysql` crea bases temporales y las borra al terminar, con una cuenta limitada a ellas. Cubre
  también las ventas simultáneas, los permisos y la restauración de respaldos.
- `tests/js` recorre el sistema en Edge. Se activa con `PLAYWRIGHT_CORE`, la ruta de
  `playwright-core`.

Sin MySQL o sin navegador, esas pruebas figuran como omitidas.

Los controles de estilo y de tipos son los mismos que corren en GitHub Actions:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
npm ci --ignore-scripts
npm run lint
```

mypy revisa ventas, stock y filtros. Uso npm para ejecutar ESLint.

## Límites

- No emite factura electrónica ni procesa pagos: registra el medio de pago.
- Una instalación atiende a un negocio, sin varios depósitos.
- El servidor corre en un solo proceso, porque parte del límite de intentos se guarda en memoria.
- Fuera de la red local necesita un proxy con HTTPS.

Para avisar de una vulnerabilidad: [SECURITY](SECURITY.md).

## Licencia

Todos los derechos reservados. Se puede leer, instalar y ejecutar para evaluarlo. Ver
[LICENSE](LICENSE).

## Próximas mejoras

- Interfaz en español e inglés, con selector de idioma. Hoy está solo en español.
- Pruebas de navegador y medición de cobertura en GitHub Actions.

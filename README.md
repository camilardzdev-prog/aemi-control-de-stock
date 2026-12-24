# Aemi Control de Stock

**Español** · [English](README.en.md)

Sistema web de stock, ventas y cuentas corrientes para comercios chicos y medianos. Se instala en
el equipo del negocio, con su propia base de datos.

> **Proyecto de portafolio.** Los datos y las capturas son ficticios, y todavía no se usa en un
> negocio real. Se puede leer, instalar y probar para evaluarlo; cualquier otro uso requiere
> autorización ([LICENSE](LICENSE)).

![Recorrido de una venta: el stock del producto, la búsqueda, el carrito con el total, la confirmación y el stock actualizado](docs/capturas/venta.gif)

## El problema

Cuando el stock se lleva en una planilla, el número no coincide con el estante, no se sabe quién lo
cambió y las ventas a crédito se anotan aparte. Acá:

- Cada unidad entra o sale con un movimiento que no se puede editar ni borrar.
- El conteo físico ajusta el stock a lo que hay en el estante. Si algo se vendió mientras tanto, pide
  contarlo de nuevo.
- Se vende al público y por mayor: listas de precios por cantidad, bultos, pedidos con reserva y
  cuenta corriente con límite de crédito.
- Cada rol ve solo lo que necesita. Los costos y márgenes requieren permiso.
- Los informes muestran qué se vende, cuánto deja y qué hay que reponer.

La [presentación](docs/PRESENTACION.md) recorre las tareas, los roles y las decisiones técnicas.

## Mi rol

Donde vivo, muchos negocios necesitan un sistema de gestión seguro. De ahí salió la idea: que un comercio o un mayorista pueda llevar el stock, las ventas, los pedidos y las cuentas de sus clientes en un solo lugar.

Yo definí qué tenía que hacer y qué iba primero. Para mí lo más importante era que una venta no se cobrara dos veces, que el stock siempre cerrara y que los respaldos sirvieran de verdad. Después me enfoqué en que fuera cómodo de usar, sobre todo para vender desde el celular.

Probándolo encontré un error que las pruebas no detectaban: si se cortaba la conexión, el botón "Reintentar" recuperaba el gráfico, pero el resto del panel seguía con error. Ahora un solo reintento recupera todo.

Busco trabajo como desarrolladora full stack junior, y este proyecto muestra cómo trabajo y cómo resuelvo problemas. Si tenés poco tiempo, empezá por los [casos resueltos](docs/CASOS.md) y después mirá la pantalla de Ventas.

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

## Cuatro problemas resueltos

1. **Una venta repetida tras un corte de red.** Cada operación lleva una clave: reintentar devuelve
   la venta original.
2. **Vender, cobrar y anular a la vez se bloqueaban entre sí.** Las tres toman los datos en el
   mismo orden.
3. **El informe de un día recorría toda la historia.** Filtrar antes de agrupar lo bajó de 195 a
   1 ms, con 60.000 ventas de prueba.
4. **Un respaldo incompleto se daba por bueno.** Ahora se comprueba su contenido y se ensaya la
   restauración.

[CASOS](docs/CASOS.md) explica la causa, el costo de cada solución y cómo se comprobó.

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

mypy revisa por ahora los módulos de ventas y stock. npm se usa solo para ESLint.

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

Todavía no están hechas:

- Interfaz en español e inglés, con selector de idioma. Hoy está solo en español.
- Pruebas de navegador y medición de cobertura en GitHub Actions.

# devtools/ — SOLO desarrollo

Esta carpeta **no se entrega** al comprador (está fuera de `scripts/release_manifest.txt`).
El comprador sigue `docs/INSTALACION.md`, que hace los mismos pasos a mano con las
plantillas de `sql/`.

## Contenido

- `crear_env_local.ps1`: genera `instance\.env` a partir de `.env.example` con secretos
  aleatorios. No los muestra y no sobrescribe un `instance\.env` existente.
- `crear_usuarios_mysql.ps1`: aplica las plantillas SQL con una cuenta administradora de
  MySQL, tomando nombres y contraseñas de `instance\.env`. La contraseña del administrador
  la pide el cliente `mysql` en la consola; el SQL completado se escribe en un temporal
  con permisos solo para tu usuario y se borra siempre al terminar.
- `medir_informe.py`: compara la consulta anterior y la actual del informe de ventas con 60.000
  ventas ficticias en una base temporal propia, que borra al terminar. Usa la cuenta
  `stock_test` y tarda menos de un minuto:
  `.\.venv\Scripts\python.exe devtools\medir_informe.py`.
- `diseno-depositos.md`: propuesta para manejar varios depósitos. No está implementada.
- `licencia-borrador.md`: datos y decisiones que faltan para la licencia comercial.
- `cuenta_tests.sql.template`: cuenta MySQL `stock_test`, limitada a las bases
  `aemicode_stock_test_%`, para ejecutar `tests/mysql/`.

## Puesta en marcha de una base (orden obligatorio)

MySQL no permite otorgar permisos sobre tablas que todavía no existen: los permisos de la
aplicación van **después** de crear el esquema y **antes** de `instalar`.

```powershell
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso usuarios
.\.venv\Scripts\flask.exe stock migrar
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso grants_app
.\.venv\Scripts\flask.exe stock instalar
.\.venv\Scripts\flask.exe stock verificar
```

- `-Paso usuarios` hace falta solo si los usuarios de MySQL no existen o cambiaste sus
  contraseñas en `instance\.env`.
- Después de cada migración que agregue tablas, repetí `-Paso grants_app` (es seguro
  repetirlo; al final corre `flask stock verificar`) y hacé un respaldo nuevo con
  `flask stock backup`: el anterior no tiene esas tablas. Si falta, `flask stock instalar` se detiene en el paso 2 sin guardar nada y
  `flask stock verificar` marca `[FALLA] permisos_app` con las tablas afectadas.
- `flask stock instalar` pide los datos del negocio y del primer administrador, y se niega
  si el sistema ya está instalado.

## Instalador de Windows

Está en `instalador/` y la guía para quien lo usa es `docs/INSTALADOR.md`. Por qué es un guion:

| Opción | A favor | En contra |
|---|---|---|
| **Guion guiado, con programas oficiales** | Se lee y se prueba completo. No redistribuye MySQL. winget baja cada programa del editor y [compara su SHA-256](https://learn.microsoft.com/en-us/windows/package-manager/winget/hash) | Muestra una consola |
| Instalador empaquetado (`.exe` o `.msi`) | Aspecto conocido | Suma una herramienta y firma digital. [Sin firma, cada versión empieza sin reputación](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) y Windows advierte |
| Contenedores | Entorno repetible | [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) pide WSL 2, virtualización y 8 GB de memoria. Es otro programa para mantener en el comercio |

El MySQL es propio, y no el que ya exista, para no pedir su clave de administración ni cambiar su
configuración.

**Probarlo** sin tocar ninguna instalación (otra carpeta, otros puertos, sin servicio ni tareas):

```powershell
$env:STOCK_PROBAR_INSTALADOR = "1"; .\.venv\Scripts\python.exe -m pytest tests\mysql\test_instalador_db.py
```

**Pendiente antes de entregarlo:** una prueba en una máquina virtual limpia, con reinicio incluido.
Además, [Python 3.12.10 es la última versión 3.12 con instalador](https://www.python.org/downloads/release/python-31212/):
las correcciones de seguridad posteriores salen solo como código fuente. Conviene pasar el sistema a
una versión de Python con instaladores vigentes.

## Armar el paquete de entrega (lo hace el titular, no el comprador)

1. Reemplazá `LICENSE`, que solo permite leer el código, por la licencia comercial definitiva.
   Sin la línea `Tipo de licencia: comercial`, el empaquetado se niega.
2. Antes de cada entrega, actualizá `VERSION` y pasá el apartado «Sin publicar» de
   `CHANGELOG.md` a esa versión.
3. Desde la raíz del proyecto:
   ```powershell
   .\.venv\Scripts\python.exe scripts\build_release.py
   ```
   Corre el control de entrega (lista blanca, búsqueda de datos sensibles y marcadores
   «a completar» en la documentación) y la batería de tests, y genera
   `dist\aemicode-stock-<versión>.zip` con su `.sha256`. Para correr solo el control, sin
   generar nada: `.\.venv\Scripts\python.exe scripts\release_check.py`.
4. Entregá el zip y el valor SHA-256 por canales separados: así el comprador puede
   comprobar la integridad antes de instalar (`docs/ACTUALIZACION.md`).

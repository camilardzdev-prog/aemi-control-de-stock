# Respaldos y restauración

## Qué respaldar

| Qué | Dónde | Cómo |
|---|---|---|
| Base de datos | MySQL (`DB_NAME`) | `flask stock backup` |
| Configuración y secretos | `instance/.env` | Copia manual a un lugar seguro (contiene contraseñas) |
| Imágenes de productos y logo del negocio | `instance/uploads/` | Copia de la carpeta |

## Respaldo de la base

```powershell
.\.venv\Scripts\flask.exe stock backup
```

- Usa el usuario de respaldos (`DB_BACKUP_USER`), que solo puede leer.
- Guarda el archivo en `instance/backups/aemicode_stock_AAAAMMDD_HHMMSS.sql`
  (o en otra carpeta con `--destino`).
- Verifica el resultado antes de informar éxito: todas las tablas y todos los triggers, una
  sola vez cada uno, la versión del esquema y el cierre "Dump completed". Si algo falta no
  guarda nada y dice qué. mysqldump **no avisa** cuando omite los triggers porque a la cuenta
  le falta el privilegio `TRIGGER`; sin ellos, la base restaurada no movería el stock.
- `flask stock verificar` repite ese control sobre el último respaldo de `instance/backups`.
- Para revisar otra copia (por ejemplo, la del disco externo):
  `flask stock verificar-respaldo RUTA\ARCHIVO.sql`.
- Que el archivo esté completo no prueba que se pueda recuperar: ensayá una restauración en
  una base aparte cada tanto. `tests/mysql/test_restauracion_db.py` lo hace en una base
  temporal y comprueba saldos, restricciones, triggers y un movimiento posterior.
- La contraseña nunca aparece en la línea de comandos ni en los registros.

**Guardá una copia fuera del equipo** (disco externo o almacenamiento privado del negocio).
Un respaldo en la misma computadora no sirve si esa computadora se pierde o se daña.

### Programarlo

El respaldo diario (y el resto de las tareas) se programa con los scripts de `tareas/`:
`tareas\windows\registrar_tareas.ps1` en Windows o `tareas/linux/crontab.ejemplo` en Linux.
Ver `SERVICIO.md`. Cada ejecución queda registrada en `instance/logs/tareas.log`.

### Servidores con GTID

Los respaldos se hacen con `--set-gtid-purged=OFF` y sirven igual con `gtid_mode` activo o no.
Con el valor por defecto de mysqldump, un servidor con GTID exigiría a la cuenta de respaldos
un privilegio global (`RELOAD` o `FLUSH_TABLES`) que no tiene ni necesita, y el archivo no se
podría restaurar en el mismo servidor (error 3546). `tests/mysql/test_gtid_db.py` lo comprueba
en un MySQL temporal.

- Al restaurar, las sentencias se registran como transacciones nuevas y, si el servidor tiene
  réplicas, llegan también a ellas.
- Este respaldo **no** sirve para crear una réplica: no guarda la posición GTID.
- Si hacés un volcado a mano en un servidor con GTID, agregá la misma opción.

## Restaurar (operación destructiva)

Restaurar **reemplaza** los datos actuales por los del respaldo. Hacelo solo si es
necesario y, antes, respaldá el estado actual.

### Por qué importa el orden

El respaldo incluye los triggers que protegen el stock y el historial. Cada trigger guarda
su **DEFINER**: la cuenta de MySQL que lo creó (`stock_migrator`) **con su host**, por
ejemplo `` `stock_migrator`@`127.0.0.1` ``. Eso tiene dos consecuencias:

- **El respaldo se carga como administrador de MySQL** (`root` u otra cuenta con privilegios
  de administración). Crear triggers a nombre de otra cuenta requiere el privilegio
  `SET_ANY_DEFINER` (`SET_USER_ID` en MySQL 8.0); con una cuenta común la carga falla con
  el **error 1227**.
- **Esa cuenta tiene que existir en el servidor, con ese mismo host.** Si no existe, la
  restauración termina sin error, pero la primera venta o movimiento falla con el
  **error 1449** ("The user specified as a definer does not exist").

Por eso los usuarios de MySQL se crean **antes** de cargar el respaldo.

### Paso a paso

1. **Detené el sistema** (el servicio o la tarea `servidor`, ver `SERVICIO.md`).
2. **Respaldá el estado actual**, si la base todavía existe: `flask stock backup`.
3. **Averiguá el DEFINER del respaldo** (no muestra contraseñas):
   ```powershell
   Select-String -Path .\instance\backups\ARCHIVO.sql -Pattern 'DEFINER=`[^`]+`@`[^`]+`' | Select-Object -First 1 | ForEach-Object { $_.Matches[0].Value }
   ```
   En Linux: `grep -o -m1 'DEFINER=`[^`]*`@`[^`]*`' ARCHIVO.sql`. Anotá el host (lo que
   va después de `@`).
4. **Comprobá que existan los usuarios**, como administrador de MySQL:
   ```sql
   SELECT user, host FROM mysql.user WHERE user IN ('stock_app', 'stock_migrator', 'stock_backup');
   ```
   - **Mismo servidor de siempre:** ya existen; seguí con el paso 5.
   - **Servidor nuevo o reinstalado:** creálos con `sql/grants.sql.template` (paso 3 de
     `INSTALACION.md`), usando como `__APP_HOST__` **el host del paso 3**, y completá
     `instance/.env` con las contraseñas nuevas. **No** ejecutes `flask stock migrar`: el
     esquema viene en el respaldo.
   - **El host cambió** (por ejemplo, antes `127.0.0.1` y ahora `localhost`, o la aplicación
     pasó a otro equipo): ver "Si cambió el host", más abajo.
5. **Recreá la base y cargá el respaldo como administrador.** En Windows usá `cmd /c` con
   `<`: pasa el archivo byte por byte. (Con `Get-Content ... | mysql`, PowerShell 5.1 puede
   cambiar las tildes y las eñes por `?`.)
   ```powershell
   mysql -u root -p -e "DROP DATABASE IF EXISTS aemicode_stock; CREATE DATABASE aemicode_stock CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
   ```
   ```powershell
   cmd /c "mysql -u root -p --default-character-set=utf8mb4 aemicode_stock < .\instance\backups\ARCHIVO.sql"
   ```
   En Linux: `mysql -u root -p --default-character-set=utf8mb4 aemicode_stock < ARCHIVO.sql`.
6. **Otorgá los permisos de la aplicación** con `sql/grants_app.sql.template` (mismo
   `__APP_HOST__` con el que se conecta la aplicación). Repetirlo no causa problemas.
7. **Verificá:**
   - `flask stock estado-migracion` y `flask stock verificar`: todo OK, incluidos `tablas`,
     `triggers` y la conciliación de stock. `[SIN VERIFICAR] triggers` significa que no se
     pudieron mirar (falta `DB_BACKUP_USER` o no conecta): no lo tomes como correcto;
   - que el DEFINER exista: 
     ```sql
     SELECT DISTINCT t.DEFINER, (SELECT COUNT(*) FROM mysql.user u
       WHERE CONCAT(u.user, '@', u.host) = t.DEFINER) AS existe
     FROM information_schema.TRIGGERS t WHERE t.TRIGGER_SCHEMA = 'aemicode_stock';
     ```
     Tiene que dar `existe = 1`.
8. **Reponé las imágenes**, si se perdieron: copiá la carpeta `uploads` respaldada a
   `instance/uploads`. Sin ellas el sistema funciona, pero no se ven las fotos ni el logo.
9. **Iniciá el sistema.**

### Si cambió el host

La aplicación se conecta con las cuentas del **host nuevo**, pero los triggers siguen
ejecutándose como `stock_migrator` del **host original**. Lo recomendado es no editar el
respaldo y crear, además, una cuenta `stock_migrator` para el host original, **bloqueada**:
nadie puede iniciar sesión con ella, pero los triggers funcionan (MySQL usa el mismo
mecanismo para sus cuentas internas).

Como administrador de MySQL, reemplazando `HOST_ORIGINAL` (paso 3) y la base si no es
`aemicode_stock`:

```sql
CREATE USER IF NOT EXISTS 'stock_migrator'@'HOST_ORIGINAL' ACCOUNT LOCK;
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES,
      TRIGGER, CREATE VIEW, SHOW VIEW, LOCK TABLES
  ON `aemicode_stock`.* TO 'stock_migrator'@'HOST_ORIGINAL';
```

Después creá las cuentas del host nuevo con `sql/grants.sql.template` (si no existen) y
seguí desde el paso 5. Si la base ya estaba restaurada y aparece el error 1449, alcanza con
crear esta cuenta: **no** hace falta volver a restaurar.

Mientras existan triggers creados por esa cuenta, no la borres. Si más adelante se aplica
una migración nueva con `flask stock migrar`, los triggers que se vuelvan a crear quedan a
nombre de la cuenta del host nuevo.

## Retención

En **Configuración → Retención** (o `PUT /api/v1/configuracion/retencion`) se definen los días
que se conservan los datos auxiliares, y `flask stock depurar` los aplica (`--simular` para ver
antes qué haría):

- claves de idempotencia ya usadas;
- correos guardados en modo "archivo";
- logs rotados.

**Nunca se borran** movimientos de stock, ventas, compras ni auditoría: son el historial que
garantiza que el stock cuadre y están protegidos por la base de datos. Para archivarlos,
exportalos a Excel/CSV.

## Control previo a la publicación

El validador exige cada tabla de los modelos y alembic_version una sola vez.
También comprueba el cierre de mysqldump. Usá la versión de la aplicación que
corresponde al esquema de la base. Esta comprobación no prueba que los datos
sean recuperables. Restaurá periódicamente en una base aislada y conciliá los saldos.

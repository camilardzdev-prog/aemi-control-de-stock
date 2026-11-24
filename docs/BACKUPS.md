# Respaldos y restauración

## Qué respaldar

| Qué | Dónde | Cómo |
|---|---|---|
| Base de datos | MySQL (`DB_NAME`) | `flask stock backup` |
| Configuración y secretos | `instance/.env` | Copia manual a un lugar seguro (contiene contraseñas) |
| Imágenes de productos | `instance/uploads/` | Copia de la carpeta |

## Respaldo de la base

```powershell
.\.venv\Scripts\flask.exe stock backup
```

- Usa el usuario de respaldos (`DB_BACKUP_USER`), que solo puede leer.
- Guarda el archivo en `instance/backups/aemicode_stock_AAAAMMDD_HHMMSS.sql`
  (o en otra carpeta con `--destino`).
- Verifica el resultado antes de informar éxito (todas las tablas y "Dump completed").
- La contraseña nunca aparece en la línea de comandos ni en los registros.

**Guardá una copia fuera del equipo** (disco externo o almacenamiento privado del negocio).
Un respaldo en la misma computadora no sirve si esa computadora se pierde o se daña.

### Programarlo

- **Windows:** Programador de tareas → tarea diaria que ejecute
  `C:\ruta\aemicode-stock\.venv\Scripts\flask.exe stock backup` con "Iniciar en"
  = la carpeta del sistema.
- **Linux:** `cron`, por ejemplo `30 2 * * * cd /opt/aemicode-stock && .venv/bin/flask stock backup`.

## Restaurar (operación destructiva)

Restaurar **reemplaza** los datos actuales por los del respaldo. Hacelo solo si estás
segura de que es necesario y, antes, hacé un respaldo del estado actual.

1. Detené el sistema (cerrá el servidor web).
2. Respaldá el estado actual: `flask stock backup`.
3. Como administrador de MySQL, recreá la base y cargá el respaldo:
   ```powershell
   mysql -u root -p -e "DROP DATABASE aemicode_stock; CREATE DATABASE aemicode_stock CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
   ```
   ```powershell
   Get-Content .\instance\backups\ARCHIVO.sql | mysql -u root -p aemicode_stock
   ```
4. Volvé a otorgar los permisos de la aplicación (`sql/grants_app.sql.template`).
5. Verificá: `flask stock estado-migracion` y `flask stock verificar`
   (la conciliación de stock debe dar OK).
6. Iniciá el sistema.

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

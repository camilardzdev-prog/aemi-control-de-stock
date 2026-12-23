# Actualizar a una versión nueva

Las actualizaciones reemplazan el **código**; los datos del negocio (`instance/` y la base)
se conservan.

1. **Respaldá** la base y la carpeta `instance/` (ver `BACKUPS.md`).
2. Detené el sistema.
3. Descomprimí la versión nueva en una carpeta nueva y copiá dentro tu `instance/` actual.
   No sobrescribas `instance/` con nada del paquete (el paquete no la trae).
4. Instalá dependencias en un entorno nuevo:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
   ```
5. Aplicá cambios de esquema (si la versión trae migraciones):
   ```powershell
   .\.venv\Scripts\flask.exe stock migrar
   ```
   Si el `CHANGELOG.md` indica tablas nuevas, volvé a ejecutar
   `sql/grants_app.sql.template` como administrador de MySQL (es seguro repetirlo).
6. Verificá: `flask stock verificar` (todo en OK, salvo `ultimo_respaldo` si hubo migraciones). El chequeo `permisos_app` falla si
   quedó alguna tabla sin los permisos de `sql/grants_app.sql.template`.
7. Si hubo migraciones, hacé un respaldo nuevo (`flask stock backup`): el anterior corresponde
   al esquema viejo y `flask stock verificar` lo marca como falla.
8. Iniciá el sistema y comprobá el inicio de sesión.

## Volver atrás

Si algo falla: detené el sistema, volvé a la carpeta anterior (con su `.venv`) y, si se
aplicó una migración, restaurá el respaldo de la base del paso 1 (`BACKUPS.md`).

## Verificar la integridad del paquete

Cada paquete viene con un archivo `.sha256`. Para comprobarlo:

```powershell
Get-FileHash .\aemicode-stock-X.Y.Z.zip -Algorithm SHA256
```

El valor debe coincidir con el del archivo `.sha256` y con el que el titular te informó
por un canal separado (por ejemplo, un mensaje distinto del que trajo el paquete). Si no
coincide, no instales: pedí un paquete nuevo.

# Puesta en servicio y tareas programadas

Cómo dejar el sistema funcionando solo: que arranque con el equipo, que haga sus respaldos
y que envíe los avisos sin que nadie tenga que acordarse. Todo corre en el equipo del
negocio, con su propia configuración (`instance/.env`); no depende de ningún servicio
externo del proveedor del sistema.

Requisito previo: la instalación completa de `docs/INSTALACION.md`, con
`flask stock verificar` terminando sin fallas.

## Qué se programa

| Tarea | Cuándo (sugerido) | Comando | Qué hace |
|---|---|---|---|
| Respaldo | Todos los días, 02:30 | `flask stock backup` | Respaldo verificado de la base en `instance/backups` |
| Depuración | Domingos, 03:30 | `flask stock depurar` | Aplica la retención de datos auxiliares (nunca borra ventas, movimientos ni auditoría) |
| Reservas vencidas | Todos los días, 00:15 | `flask stock liberar-reservas` | Libera el stock de pedidos reservados con el presupuesto vencido (solo si está activado). El pedido queda abierto |
| Resumen diario | Todos los días, 07:00 | `flask stock resumen-diario` | Ventas del día anterior a los usuarios elegidos (solo si está activado) |
| Aviso de stock | Todos los días, 08:00 | `flask stock avisar-stock` | Productos agotados o con stock bajo (solo si está activado y hay alertas) |

El resultado de cada ejecución queda en `instance/logs/tareas.log` (fecha, salida y código:
0 = correcto). Un resumen o aviso ya enviado ese día no se repite aunque la tarea corra
dos veces.

Las reservas vencidas se liberan solo si se activa en Configuración → Políticas comerciales.
En una instalación anterior a esta tarea hay que volver a ejecutar `registrar_tareas.ps1`
(Windows) o agregar su línea al cron (Linux).

## Windows

Todo se hace con el **Programador de tareas** de Windows; no hace falta instalar nada más.

1. Abrí PowerShell con **Ejecutar como administrador** y andá a la carpeta del sistema.
2. Mirá qué se va a crear, sin cambiar nada:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\tareas\windows\registrar_tareas.ps1 -Simular -IncluirServidor
   ```
3. Crealas. Con `-IncluirServidor`, además, el sistema arranca solo al encender el equipo
   (aunque nadie inicie sesión) y se reinicia si se detiene por un error:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\tareas\windows\registrar_tareas.ps1 -IncluirServidor
   ```
   Los horarios se cambian con `-HoraRespaldo`, `-HoraDepuracion`, `-HoraReservas`, `-HoraResumen` y
   `-HoraAvisoStock` (formato `HH:MM`); volver a correr el script actualiza las tareas.
4. Probá una tarea en el momento y revisá el log:
   ```powershell
   Start-ScheduledTask -TaskPath '\aemicode-stock\' -TaskName respaldo
   Get-Content .\instance\logs\tareas.log -Tail 20
   ```

Las tareas quedan en la carpeta **aemicode-stock** del Programador de tareas, con la
cuenta de Windows que las creó, sin guardar su contraseña. Para quitarlas todas:
`registrar_tareas.ps1 -Quitar`.

`-ExecutionPolicy Bypass` solo afecta a esa ejecución del script; no cambia la política
de seguridad del equipo.

### Servidor en Windows

La aplicación queda escuchando en `STOCK_HOST:STOCK_PORT` de `instance/.env` (por defecto
`127.0.0.1:8000`, solo accesible desde el mismo equipo). Para usarla desde otras
computadoras de la red local poné `STOCK_HOST=0.0.0.0`, habilitá ese puerto en el Firewall
de Windows **solo para la red privada** y entrá con `http://<ip-del-equipo>:8000`.
La salida del servidor queda en `instance/logs/servidor.log`.

## Linux

1. Creá un usuario sin privilegios dueño de la carpeta del sistema (por ejemplo `aemicode`).
2. **Servicio:** adaptá y copiá `tareas/linux/aemicode-stock.service` (las instrucciones
   están al principio del archivo):
   ```bash
   sudo cp tareas/linux/aemicode-stock.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now aemicode-stock
   ```
   El servicio solo puede escribir en `instance/` y se reinicia si falla.
3. **Tareas:** adaptá las rutas de `tareas/linux/crontab.ejemplo` y cargalas con
   `crontab -u aemicode -e`. Los horarios de cron usan la zona horaria del servidor.
4. Probá una tarea: `bash tareas/linux/ejecutar.sh verificar` y revisá
   `instance/logs/tareas.log`.

## Acceso desde fuera de la red local (HTTPS)

Si el sistema se va a usar desde Internet, **no** expongas el puerto de la aplicación
directamente. Poné delante un servidor web (IIS, Nginx, Caddy u otro que administre el
negocio) con certificado HTTPS, que reenvíe a `127.0.0.1:8000`, y en `instance/.env`:

```
SESSION_COOKIE_SECURE=1
TRUSTED_PROXY_COUNT=1
```

Si ese servidor web sirve los archivos de `app/static` por su cuenta, tiene que reenviar a
la aplicación las rutas `/static/v/` (archivos versionados, ver `ARQUITECTURA.md`).

## Revisión periódica

- `flask stock verificar` después de cada actualización y una vez por mes.
- Revisar `instance/logs/tareas.log` (un código distinto de 0 indica un problema).
- Comprobar que exista una copia de los respaldos **fuera del equipo** (ver `BACKUPS.md`).
- Probar el correo cuando cambie la cuenta o la contraseña:
  `flask stock probar-correo --para <email>` o **Configuración → Enviar prueba**.

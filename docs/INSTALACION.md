# Instalación

> Cubre la instalación completa de la base y del primer administrador. La puesta en
> servicio (arranque automático, tareas programadas y HTTPS) está en `SERVICIO.md`, y la
> lista de control de la entrega en `ENTREGA.md`.

En Windows, el **instalador** hace estos pasos solo: ver `INSTALADOR.md`. Esta guía sirve para Linux,
para usar un MySQL existente o para hacerlo a mano.

## Requisitos

- Python 3.12
- MySQL 8.0 o superior (recomendado 8.4 LTS), instalado y administrado por el negocio
- Un usuario administrador de MySQL para el paso de creación de usuarios

## 1. Copiar el sistema

Descomprimir el paquete en una carpeta **que no sea pública en un servidor web**
(por ejemplo `C:\aemicode-stock` o `/opt/aemicode-stock`).

## 2. Entorno de Python

```powershell
cd C:\aemicode-stock
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
```

En Linux: `python3.12 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.lock`.

## 3. Base de datos y usuarios (paso 1 de 2)

1. Abrir `sql/grants.sql.template`, guardar una copia, reemplazar los marcadores
   `__DB_NAME__`, `__APP_HOST__` y las tres contraseñas.
2. Ejecutarla como administrador de MySQL:
   ```powershell
   mysql -u root -p < grants_completado.sql
   ```
3. **Borrar** la copia completada (contiene contraseñas).
4. En la misma sesión de administrador, permitir que el usuario de migraciones cree los
   triggers. Hace falta porque MySQL 8 trae activo el registro binario:
   ```sql
   SET PERSIST log_bin_trust_function_creators = 1;
   ```

Se crean tres usuarios con permisos mínimos:

| Usuario | Uso |
|---|---|
| `stock_app` | La aplicación en funcionamiento |
| `stock_migrator` | Solo `flask stock migrar` (crea/actualiza el esquema) |
| `stock_backup` | Solo respaldos |

## 4. Configuración

```powershell
mkdir instance
copy .env.example instance\.env
```

Completar `instance/.env`: `SECRET_KEY` (generar con el comando indicado en el archivo),
datos de conexión y las contraseñas de los tres usuarios.

`SESSION_COOKIE_SECURE=1` hace que la sesión solo viaje por HTTPS. En el mismo equipo
(`http://127.0.0.1:8000`) funciona igual, pero desde otra computadora por `http://` **no se
puede iniciar sesión**. Lo recomendable es usar HTTPS (ver `SERVICIO.md`); si la red local es
de confianza y no hay certificado, `0` lo permite, con las contraseñas viajando sin cifrar.

Verificar (`stock_app` todavía no tiene permisos; recién se conecta después del paso 6):

```powershell
.\.venv\Scripts\flask.exe stock verificar-config
```

## 5. Crear el esquema

```powershell
.\.venv\Scripts\flask.exe stock migrar
.\.venv\Scripts\flask.exe stock estado-migracion
```

Para revisar el SQL sin ejecutarlo: `flask stock sql-migracion --salida esquema.sql`.

Si avisa que MySQL no permite crear triggers (error **1419**), falta el punto 4 del paso 3.
Lo comprueba antes de empezar, así que alcanza con ejecutarlo y repetir `migrar`.

## 6. Permisos de la aplicación (paso 2 de 2)

Completar `sql/grants_app.sql.template` con los mismos `__DB_NAME__` y `__APP_HOST__` y
ejecutarlo como administrador de MySQL. Desde ese momento `stock_app` puede operar, pero
**no puede** borrar ni modificar movimientos de stock, auditoría ni detalles de ventas y compras.

## 7. Datos del negocio y primer administrador

```powershell
.\.venv\Scripts\flask.exe stock instalar
```

El comando:

1. aplica el esquema si falta (es seguro repetirlo);
2. verifica la conexión y que `stock_app` tenga **todos** los permisos del paso 6 (los
   compara tabla por tabla con `sql/grants_app.sql.template`); si falta alguno se detiene
   sin guardar nada y dice en qué tablas;
3. pide nombre del negocio, CUIT (opcional, se valida el dígito verificador), moneda
   (ARS por defecto), zona horaria, el descuento máximo de los empleados (opcional: sin
   definirlo solo descuenta el administrador) y los datos del primer administrador;
4. crea **solo** la configuración del negocio y ese administrador. No carga productos,
   categorías, proveedores ni datos de ejemplo.

La contraseña no se muestra al escribirla, debe tener al menos 12 caracteres y se guarda
con Argon2id (nunca en texto legible). Si algún dato es inválido no se guarda nada.
Si el sistema ya está instalado, el comando se niega y no modifica ningún dato.

## 8. Verificación integral

```powershell
.\.venv\Scripts\flask.exe stock verificar
```

Revisa conexión, versión del esquema, instalación, que el stock de cada variante coincida
con la suma de sus movimientos y que el usuario de la aplicación no tenga privilegios de
más (`privilegios_app`) ni le falten (`permisos_app`). También controla el último respaldo;
hasta hacer el primero (`flask stock backup`) muestra una advertencia. Termina con código 0 si
todo está bien. Conviene ejecutarlo después de instalar, de actualizar y periódicamente.

Para abrir el sistema: `.\.venv\Scripts\python.exe wsgi.py` y entrar a
`http://127.0.0.1:8000`. El arranque automático se explica en `SERVICIO.md`.

## 9. Correo (opcional)

Los avisos de stock y los pedidos de reposición usan el servidor de correo **del negocio**.
En `instance/.env` completá `MAIL_SMTP_HOST`, `MAIL_SMTP_PORT`, `MAIL_SMTP_SEGURIDAD`,
`MAIL_SMTP_USUARIO`, `MAIL_SMTP_PASSWORD` y `MAIL_REMITENTE`, y recién entonces poné
`MAIL_MODO=smtp`. Para que los correos no terminen en spam, el dominio del remitente debe
tener SPF, DKIM y DMARC configurados (lo hace quien administra el dominio).

Mientras tanto, `MAIL_MODO=archivo` guarda cada correo en `instance/correos/` sin enviarlo,
para revisar cómo se ven. Los destinatarios se cargan desde el sistema
(**Configuración → Avisos de stock** y **Resumen diario de ventas**), no en archivos.

**Gmail o Google Workspace:** `.env.example` trae los valores y los pasos. En resumen: se
necesita una *contraseña de aplicación* (requiere la verificación en 2 pasos activa; la
contraseña normal de la cuenta no sirve), que se puede pegar con o sin los espacios con que
la muestra Google. Al arrancar, el sistema advierte si el remitente no coincide con la
cuenta o si la contraseña no parece de aplicación.

**Probar el correo** (respeta `MAIL_MODO`; con `archivo` no sale nada):

```powershell
.\.venv\Scripts\flask.exe stock probar-correo --para [tu-email]
```

o desde **Configuración → Enviar prueba**. Si falla, el mensaje indica la causa probable
(contraseña de aplicación rechazada, límite diario de envíos superado, puerto o seguridad
incorrectos, sin conexión). Fuera de producción (`APP_ENV` distinto de `production`) los
correos nunca salen del equipo salvo que se agregue `MAIL_PERMITIR_ENVIO_REAL=1`.

El aviso de stock (`flask stock avisar-stock`) y el resumen diario de ventas
(`flask stock resumen-diario`) se programan como se explica en `SERVICIO.md`. El resumen
solo se envía a usuarios activos del sistema, y los costos solo a quien puede verlos.

## 10. Respaldos

Ver `docs/BACKUPS.md`. Mínimo recomendado: `flask stock backup` diario y una copia fuera del equipo.

## Qué protege la base de datos por sí misma

Aun ante un error de programación o un acceso directo con el usuario de la aplicación:

- el stock nunca queda negativo y solo cambia registrando un movimiento;
- los movimientos, la auditoría y los detalles de ventas y compras no se pueden modificar
  ni borrar;
- una venta o compra no se borra: solo se anula, y una vez anulada no cambia más;
- los totales de ventas y compras deben cuadrar con sus importes.

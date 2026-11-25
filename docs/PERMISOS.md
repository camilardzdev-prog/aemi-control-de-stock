# Roles y permisos

El sistema tiene cinco roles. **Todo está bloqueado por defecto**: cada pantalla y cada
operación exige una sesión iniciada y, si corresponde, un permiso explícito. El control
se hace en el servidor; ocultar un botón en pantalla no es lo que protege los datos.

| Rol | Para quién |
|---|---|
| **Administrador** | Dueño o responsable: todo, incluidos costos, usuarios y configuración |
| **Empleado** | Atención general: vende, consulta y registra entradas de mercadería |
| **Caja** | Solo vende y consulta ventas |
| **Depósito** | Mercadería: compras, ajustes, conteos y movimientos (sin costos históricos ni márgenes) |
| **Auditor** | Solo lectura para control: ventas, movimientos, informes y auditoría, **nunca** costos ni márgenes |

Solo quien tiene `productos.ver_costos` ve precios de compra, márgenes, valor del
inventario y totales de compras. Para el resto (por ejemplo el Auditor), la API los omite
y en la auditoría aparecen como "[oculto: requiere permiso para ver costos]".

## Matriz

| Permiso | Qué permite | Administrador | Empleado | Caja | Depósito | Auditor |
|---|---|:-:|:-:|:-:|:-:|:-:|
| `productos.ver` | Ver productos, variantes y stock | ✅ | ✅ | ✅ | ✅ | ✅ |
| `productos.ver_costos` | Ver precios de compra, márgenes y valor del inventario | ✅ | ❌ | ❌ | ❌ | ❌ |
| `productos.editar` | Crear, editar y desactivar productos y variantes | ✅ | ❌ | ❌ | ❌ | ❌ |
| `categorias.editar` | Crear y editar categorías | ✅ | ❌ | ❌ | ❌ | ❌ |
| `ventas.registrar` | Registrar ventas | ✅ | ✅ | ✅ | ❌ | ❌ |
| `ventas.ver` | Consultar ventas | ✅ | ✅ | ✅ | ❌ | ✅ |
| `ventas.anular` | Anular ventas | ✅ | ❌ | ❌ | ❌ | ❌ |
| `compras.registrar` | Registrar entradas por compra (sin consultar compras ni costos históricos si no tiene `compras.ver`) | ✅ | ✅ | ❌ | ✅ | ❌ |
| `compras.ver` | Consultar compras y sus costos | ✅ | ❌ | ❌ | ❌ | ❌ |
| `compras.anular` | Anular compras (devuelve al proveedor el stock que entró) | ✅ | ❌ | ❌ | ❌ | ❌ |
| `stock.ajustar` | Registrar ajustes, pérdidas, dañados, devoluciones y conteos físicos | ✅ | ❌ | ❌ | ✅ | ❌ |
| `movimientos.ver` | Consultar el historial de movimientos y la conciliación de stock | ✅ | ❌ | ❌ | ✅ | ✅ |
| `proveedores.ver` | Ver proveedores | ✅ | ✅ | ❌ | ✅ | ✅ |
| `proveedores.editar` | Crear y editar proveedores | ✅ | ❌ | ❌ | ❌ | ❌ |
| `informes.ver` | Ver informes | ✅ | ❌ | ❌ | ❌ | ✅ |
| `informes.exportar` | Exportar a Excel/CSV | ✅ | ❌ | ❌ | ❌ | ✅ |
| `importacion.ejecutar` | Importar productos desde Excel/CSV | ✅ | ❌ | ❌ | ❌ | ❌ |
| `usuarios.administrar` | Crear, editar, desactivar usuarios y restablecer contraseñas | ✅ | ❌ | ❌ | ❌ | ❌ |
| `configuracion.administrar` | Datos del negocio, moneda y preferencias | ✅ | ❌ | ❌ | ❌ | ❌ |
| `backups.administrar` | Crear y descargar copias de seguridad | ✅ | ❌ | ❌ | ❌ | ❌ |
| `auditoria.ver` | Consultar el registro de auditoría | ✅ | ❌ | ❌ | ❌ | ✅ |

## Sesiones

- **Inicio de sesión** con email y contraseña. Si falla, el mensaje es siempre el mismo
  ("Email o contraseña incorrectos"), exista o no la cuenta.
- **Bloqueo temporal:** después de 5 intentos fallidos la cuenta queda bloqueada 15 minutos
  (configurable con `LOGIN_MAX_INTENTOS` y `LOGIN_BLOQUEO_MINUTOS`). Un administrador
  puede desbloquearla al restablecer la contraseña.
- **Vencimiento:** la sesión se cierra tras 30 minutos sin actividad
  (`SESSION_IDLE_MINUTES`) y, en cualquier caso, a las 12 horas (`SESSION_MAX_HORAS`).
- **Cerrar sesión** cierra la sesión **en todos los dispositivos** de ese usuario.
- Cambiar la propia contraseña cierra las demás sesiones (el dispositivo actual sigue).
- Si un administrador **desactiva** a un usuario, le **cambia el rol** o le **restablece la
  contraseña**, las sesiones abiertas de ese usuario se cierran de inmediato.

## Reglas de protección

- Un administrador no puede quitarse a sí mismo el rol ni desactivar su propia cuenta.
- Siempre debe quedar al menos un administrador activo.
- Los usuarios no se borran: se desactivan, para conservar el historial de quién hizo qué.
- Todas estas acciones quedan registradas en la auditoría (sin contraseñas).

## Contraseñas

Mínimo 12 caracteres; se rechazan las obvias y las que contienen el nombre o el email.
Se recomienda una frase de varias palabras. Se guardan con Argon2id: nadie, ni siquiera
quien administra el servidor, puede leerlas.

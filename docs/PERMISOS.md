# Roles y permisos

El sistema tiene cinco roles. **Todo está bloqueado por defecto**: cada pantalla y cada
operación exige una sesión iniciada y, si corresponde, un permiso explícito. El control
se hace en el servidor; ocultar un botón en pantalla no es lo que protege los datos.

| Rol | Para quién |
|---|---|
| **Administrador** | Dueño o responsable: todo, incluidos costos, usuarios y configuración |
| **Empleado** | Atención general: vende, consulta y registra entradas de mercadería |
| **Caja** | Vende y consulta ventas; ve clientes y saldos, y registra cobros de cuenta corriente |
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
| `auditoria.ver` | Consultar el registro de auditoría | ✅ | ❌ | ❌ | ❌ | ✅ |
| `clientes.ver` | Ver clientes y su historial de ventas y pedidos | ✅ | ✅ | ✅ | ❌ | ✅ |
| `clientes.editar` | Crear y editar clientes (condición comercial y límite de crédito) | ✅ | ❌ | ❌ | ❌ | ❌ |
| `precios.editar` | Crear listas de precios y escalas por cantidad; aplicar una lista a mano; descontar sin tope | ✅ | ❌ | ❌ | ❌ | ❌ |
| `pedidos.ver` | Consultar pedidos y presupuestos | ✅ | ✅ | ❌ | ✅ | ✅ |
| `pedidos.registrar` | Crear, reservar, convertir en venta y cancelar pedidos | ✅ | ✅ | ❌ | ❌ | ❌ |
| `ventas.credito` | Vender a cuenta corriente | ✅ | ❌ | ❌ | ❌ | ❌ |
| `cuentas.ver` | Consultar saldos y movimientos de cuenta corriente | ✅ | ❌ | ✅ | ❌ | ✅ |
| `cobros.registrar` | Registrar cobros de cuenta corriente e imputarlos a ventas | ✅ | ❌ | ✅ | ❌ | ❌ |
| `cobros.anular` | Anular cobros de cuenta corriente | ✅ | ❌ | ❌ | ❌ | ❌ |

Operativa mayorista (desde la versión de esquema 0003): **Empleado** arma presupuestos y
pedidos; **Caja** consulta saldos y registra cobros de cuenta corriente; **Depósito** ve los
pedidos para preparar la mercadería; **Auditor** consulta clientes, pedidos y cuentas. Vender
a cuenta corriente, editar listas de precios y anular cobros queda solo para el
administrador. Convertir un pedido en venta exige además `ventas.registrar`. Ninguna de
estas pantallas muestra costos ni márgenes.

## Descuentos

**De fábrica solo descuenta el administrador.** Para que lo haga quien registra ventas, un
administrador define el porcentaje máximo al instalar o en Configuración → Políticas
comerciales, que muestra con palabras qué está permitido. El tope se controla en el servidor,
tanto en ventas como al convertir pedidos, y no alcanza a quien tiene `precios.editar`.

El único descuento es sobre el total de la venta: no hay descuento por línea ni se puede escribir
un precio al vender. El precio de una lista, incluso por cantidad, no es un descuento: lo define
quien tiene `precios.editar`, que también asigna la lista de cada cliente. Cada descuento queda en
la venta y en la auditoría, y cada cambio del tope también se audita.

## Sesiones

- **Inicio de sesión** con email y contraseña. Si falla, el mensaje es siempre el mismo
  ("Email o contraseña incorrectos"), exista o no la cuenta.
- **Bloqueo temporal:** después de 5 intentos fallidos la cuenta queda bloqueada 15 minutos
  (configurable con `LOGIN_MAX_INTENTOS` y `LOGIN_BLOQUEO_MINUTOS`), sin importar desde cuántas
  conexiones se intente. Un administrador puede desbloquearla al restablecer la contraseña.
- **Dispositivos conocidos:** el bloqueo no alcanza a los navegadores que ya ingresaron a esa
  cuenta en los últimos 180 días. Así, quien solo conoce un email no puede dejar afuera a su
  dueño. Cada navegador conocido tiene su propio límite de 5 intentos cada 15 minutos. Es la técnica
  de [cookies de dispositivo](https://owasp.org/www-community/Slow_Down_Online_Guessing_Attacks_with_Device_Cookies)
  que describe OWASP.
- **Lo que no cubre:** durante un ataque, un navegador nuevo, o uno al que se le borraron las
  cookies, tiene que esperar. El contador de los navegadores conocidos se guarda en memoria y se
  reinicia con el servidor. No hay segundo factor.
- **Vencimiento:** la sesión se cierra tras 30 minutos sin actividad
  (`SESSION_IDLE_MINUTES`) y, en cualquier caso, a las 12 horas (`SESSION_MAX_HORAS`).
- **Carga a medio hacer** (`static/js/core/borrador.js`): si la sesión vence con una venta, un pedido,
  una compra o un movimiento sin confirmar, queda en `sessionStorage` de esa pestaña hasta 12 horas.
  Guarda lo escrito y los números internos de productos y cliente. Solo lo recupera el mismo usuario;
  se borra si ingresa otro o al cerrar sesión.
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

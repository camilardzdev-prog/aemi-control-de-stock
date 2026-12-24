# Diseño: varios depósitos

Propuesta sin implementar. El sistema actual maneja un solo stock por producto.

## Qué resuelve

Un negocio con local y depósito necesita saber cuánto hay en cada lugar, mover mercadería entre
ellos y vender desde el que corresponde. Quien tiene un solo lugar no debería notar nada.

## Alcance mínimo

| Incluye | Queda afuera |
|---|---|
| Depósito «Principal» con todo lo existente | Varios depósitos en una misma venta |
| Stock por depósito, además del total | Mercadería «en tránsito» |
| Transferencias inmediatas | Stock mínimo y precios por depósito |
| Un depósito por venta, compra, pedido, ajuste y conteo | Usuarios limitados a un depósito |
| Inventario y movimientos filtrados por depósito | Ubicaciones internas (pasillo, estante) |

**Función apagada.** No hay un interruptor: con un solo depósito activo no aparecen selectores,
columnas ni datos nuevos en la API. Lo único visible es una sección en Configuración, solo para
el administrador, con el botón «Agregar depósito».

## Modelo

La idea central es que **`variantes.stock_actual` sigue siendo el total**. Las pantallas, los
informes, las alertas y los controles que hoy lo leen siguen funcionando sin cambios.

| Tabla | Cambio |
|---|---|
| `depositos` (nueva) | `id`, `nombre` único, `activo`. El 1 es «Principal»: cambia de nombre, no se desactiva |
| `stock_depositos` (nueva) | `deposito_id`, `variante_id`, `cantidad >= 0`. Clave: los dos primeros |
| `transferencias` (nueva) | Número, origen, destino (distintos), usuario, fecha, motivo y clave de idempotencia. No se modifica ni se borra |
| `movimientos_stock` | `deposito_id`, dos tipos nuevos (`transferencia_salida` y `transferencia_entrada`) y la referencia `transferencia` |
| `ventas`, `compras`, `pedidos` | `deposito_id`, que no cambia después de guardar |

Una transferencia de 3 unidades son dos movimientos en la misma transacción: sale 3 de un
depósito y entra 3 en el otro. El total pasa de 10 a 7 y vuelve a 10, así que la cadena
`stock_anterior` → `stock_posterior` y la conciliación actual siguen valiendo.

**Triggers**

- `trg_movimientos_stock_ai` actualiza también `stock_depositos`. La restricción `cantidad >= 0`
  impide que un depósito quede en negativo aunque el total alcance.
- La cuenta `stock_app` solo recibe `SELECT` sobre `stock_depositos`: el saldo cambia únicamente
  por un movimiento.
- `trg_ventas_bu`, `trg_compras_bu` y `trg_pedidos_bu` suman `deposito_id` a los datos que no
  cambian. `transferencias` recibe los dos triggers de historial inmutable.

## Qué toca en cada parte

| Parte | Cambio |
|---|---|
| Movimientos | `registrar_movimiento` exige el depósito, sin valor por defecto: un olvido falla en las pruebas en lugar de ir a Principal |
| Ventas | Validan contra el saldo del depósito elegido, menos lo reservado ahí |
| Compras | La mercadería entra en un depósito |
| Pedidos y reservas | El pedido guarda su depósito. Disponible = saldo del depósito − reservado en ese depósito. Convertir usa el mismo |
| Anulaciones | La mercadería vuelve al depósito de la venta. Anular una compra exige que siga en el depósito donde entró |
| Ajustes y conteos | Son de un depósito. Hoy el conteo compara con el total: con dos depósitos daría un ajuste equivocado, por eso no puede quedar sin adaptar |
| Alertas y avisos | Siguen usando el total. Muestran cuánto hay en cada depósito |
| Informes | Inventario, valor y movimientos aceptan un filtro. **Las transferencias se excluyen de entradas y salidas**: si no, mover 100 unidades se vería como 100 compradas y 100 vendidas |
| Importación y alta de productos | El stock inicial entra en un depósito, Principal si no se indica |
| Exportaciones | Con dos o más depósitos, una columna por depósito |
| API | `stock_actual` no cambia. `deposito_id` es opcional con un depósito y obligatorio con varios |
| Reintentos | El depósito por defecto se completa **después** de calcular la huella del pedido. Si no, un reintento iniciado antes de actualizar se rechazaría |
| Permisos | `depositos.administrar` (Administrador) y `stock.transferir` (Administrador y Depósito) |
| Conciliación | Dos controles más: cada saldo coincide con sus movimientos y la suma de depósitos coincide con el total |
| Respaldos | Se agregan las tablas y los triggers a la lista esperada. Los respaldos de la versión anterior se informan como tales |

## Orden de bloqueos

Hoy: pedido → variantes → cliente → ventas y cobros → secuencia. Se agrega un paso:

**pedido o compra → depósitos → variantes → cliente → ventas y cobros → secuencia**

- Los depósitos se bloquean por `id` ascendente con `FOR SHARE`: varias ventas simultáneas no se
  esperan entre sí. Desactivar un depósito usa `FOR UPDATE`, así que espera a las operaciones en
  curso y después comprueba que esté vacío.
- La fila de la variante sigue ordenando todo lo que pasa con ese producto, en cualquier depósito.
  Dos ventas del mismo producto en depósitos distintos se esperan un instante, igual que hoy.
- Los saldos por depósito se leen con la variante ya bloqueada. No hace falta bloquearlos aparte.
- Dos transferencias opuestas (A → B y B → A) toman los bloqueos en el mismo orden.

## Migración 0004

1. Comprobar la conciliación. Si algo no cuadra, detenerse sin cambiar nada.
2. Crear `depositos` con «Principal» y `stock_depositos` con el stock actual de cada variante.
3. Agregar `deposito_id` con valor 1 a movimientos, ventas, compras y pedidos. MySQL completa las
   filas existentes sin ejecutar los triggers que protegen el historial.
4. Ampliar los tipos de movimiento, crear `transferencias` y reemplazar los triggers.
5. Comprobar los saldos por depósito.
6. Volver a otorgar los permisos con `sql/grants_app.sql.template` y hacer un respaldo nuevo.

Se aplica con el sistema detenido y un respaldo previo: MySQL no deshace un cambio de estructura si
falla por la mitad.

**Volver atrás.** Se permite mientras exista solo Principal y no haya transferencias. Si ya se usó,
la migración se niega, como la 0003, porque se perdería información. En ese caso queda restaurar el
respaldo previo, con la pérdida de lo cargado después.

## Ensayo del modelo

Se probó en una base temporal, ya borrada, con SQL directo. No es la implementación.

- Con 25.000 movimientos y 60.000 ventas ficticias, los cambios de estructura tardaron 2,3 segundos.
- Todas las filas anteriores quedaron en Principal.
- Una transferencia de 3 sobre 10 dejó 7 y 3, con el total en 10.
- Sacar 4 de un depósito con 3 fue rechazado por la base, aunque el total alcanzaba.
- Cancelar una transferencia por la mitad no dejó cambios.
- La conciliación actual y la nueva dieron cero diferencias.

No se probaron operaciones simultáneas, la vuelta atrás ni la restauración de un respaldo.

## Riesgos

| Riesgo | Cómo se reduce |
|---|---|
| Vender desde el depósito equivocado | Mostrar siempre el depósito en el carrito y recordar el último usado en ese equipo |
| Una consulta nueva que olvide el depósito | Parámetro obligatorio y pruebas con dos depósitos en cada operación |
| Informes inflados por las transferencias | Excluirlas de los totales y probarlo |
| Migración interrumpida | Sistema detenido, respaldo verificado y ensayo sobre una copia restaurada |
| Olvidar los permisos nuevos | `flask stock verificar` ya informa qué tablas no tienen permisos |

## Pruebas necesarias

- **Sin cambios visibles:** la suite actual pasa completa, sin modificar sus expectativas, con un
  solo depósito.
- **Migración:** 0003 → 0004 con datos, vuelta atrás permitida y vuelta atrás rechazada.
- **Operaciones:** vender, comprar, reservar, convertir, anular, contar e importar con dos depósitos.
- **Simultaneidad:** dos ventas de la última unidad de un depósito, transferencias opuestas, venta
  contra transferencia y venta contra desactivación.
- **Base de datos:** saldo negativo por depósito, escritura directa del saldo y cambios al historial.
- **Informes:** las transferencias no cuentan como entradas ni salidas.
- **Respaldo:** restaurar, transferir y conciliar.
- **Permisos y reintentos:** cada rol, y repetir una transferencia con la misma clave.

## Etapas

1. Migración, triggers, conciliación y respaldo, con todo en Principal.
2. Operaciones con depósito y alta de depósitos.
3. Transferencias.
4. Pantallas, informes, exportaciones y guías.

Cada etapa deja el sistema funcionando. El alta de un segundo depósito se habilita al terminar la
cuarta.

## Decisiones comerciales

| # | Pregunta | Recomendación |
|---|---|---|
| 1 | Si no alcanza en el depósito elegido, ¿se puede tomar de otro? | No. Avisar cuánto hay en los demás y pedir una transferencia |
| 2 | ¿La transferencia es inmediata o el destino confirma que llegó? | Inmediata. La confirmación conviene cuando hay camiones o personas distintas en cada lugar |
| 3 | ¿Se puede transferir mercadería reservada para un pedido? | No. Primero se libera el pedido |
| 4 | ¿El stock mínimo es del total o de cada depósito? | Del total. Por depósito obliga a cargar y mantener un mínimo por lugar |
| 5 | ¿Quién transfiere? | Administrador y Depósito |
| 6 | ¿Cada persona trabaja en un solo depósito? | Por ahora, todos ven todos. Se recuerda el último usado, sin restringir |
| 7 | Al anular una venta, ¿adónde vuelve la mercadería? | Al depósito de donde salió. Si está desactivado, primero se reactiva |
| 8 | ¿Cuándo se puede desactivar un depósito? | Con stock cero y sin pedidos abiertos o reservados |
| 9 | ¿Cómo se corrige una transferencia equivocada? | Con otra en sentido contrario. No se borra ni se edita |

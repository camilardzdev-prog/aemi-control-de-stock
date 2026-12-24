# Aemi Control de Stock: presentación

## Qué problema resuelve y para quién

Un comercio que lleva el stock en planillas suele tener tres problemas: el número no coincide
con el estante, nadie sabe quién lo cambió y las ventas a crédito se anotan aparte.

Este sistema reúne productos, compras, ventas, pedidos y cuentas corrientes, y deja registrado
cada cambio de stock. Está pensado para comercios y distribuidoras chicas o medianas que venden
al público, por mayor o de las dos formas.

## Cómo se usa

### Tareas principales

| Tarea | Recorrido |
|---|---|
| **Cargar productos** | *Productos → Nuevo producto*: nombre, categoría y una o más variantes con SKU, precios, stock inicial y mínimo. Para muchos a la vez, *Importación*: se sube un Excel o CSV, se revisan los errores fila por fila y recién entonces se confirma. |
| **Registrar una compra** | *Compras*: proveedor, productos, cantidades (unidades o bultos) y costo. El stock sube en el momento. |
| **Vender** | *Ventas*: se busca por nombre o SKU, o se escanea el código. El servidor cotiza según el cliente y la cantidad. Al confirmar, descuenta stock y numera el comprobante. |
| **Tomar un pedido** | *Pedidos*: un presupuesto no mueve stock. Si se reserva, esas unidades dejan de estar disponibles para otras ventas. Después se convierte en venta o se cancela. |
| **Cobrar una cuenta corriente** | *Clientes → ficha del cliente*: muestra saldo, crédito disponible y ventas pendientes. El cobro se aplica a las más antiguas o a las que se elijan. |
| **Corregir el stock** | *Movimientos*: ajustes, pérdidas y devoluciones. Nada se borra: una corrección es otro movimiento. |
| **Contar la mercadería** | *Conteo físico*: se busca o escanea cada producto, se escribe cuánto hay y se ve la diferencia. Al confirmar, con un motivo, se ajusta el stock. Si un producto se movió durante el conteo, no se ajusta nada y se pide contarlo de nuevo. |
| **Analizar** | *Informes* y *Análisis*: ventas, márgenes, más vendidos, baja rotación y reposición por proveedor. Se exporta a Excel o CSV. |
| **Respaldar** | `flask stock backup`, a mano o programado. Comprueba que el archivo esté completo antes de darlo por bueno. |

![Pantalla de Ventas con tres productos y el total](capturas/ventas.png)

![Análisis de los últimos 30 días, en modo oscuro](capturas/analisis-oscuro.png)

En el celular, cada producto del carrito ocupa una ficha y el total queda siempre a la vista:

![Venta en el celular](capturas/ventas-celular.png)

Los comercios, productos y ventas de las capturas son ficticios. Las imágenes de los productos son
ilustraciones hechas para este proyecto.

### Según el rol

| Rol | Un día típico |
|---|---|
| **Administrador** | Precios, compras, usuarios, configuración y márgenes. |
| **Empleado** | Vende, arma pedidos y recibe mercadería. No ve costos históricos. |
| **Caja** | Vende y registra cobros de cuenta corriente. |
| **Depósito** | Recibe compras, ajusta stock, hace conteos y consulta pedidos para prepararlos. |
| **Auditor** | Consulta ventas, movimientos, informes y auditoría, sin costos ni márgenes. |

La matriz completa está en [PERMISOS](PERMISOS.md).

La puesta en marcha está paso a paso en [INSTALACION](INSTALACION.md) y [ENTREGA](ENTREGA.md), y
las capas del sistema, en [ARQUITECTURA](ARQUITECTURA.md).

## Decisiones técnicas

Cada una con el problema que atiende, lo que se ganó, la alternativa habitual y su costo. Cuatro
problemas concretos, con su causa y sus pruebas, están en [CASOS](CASOS.md).

### El stock es un libro de movimientos
- **Problema:** si el stock es un número editable, un error no deja rastro.
- **Decisión:** solo cambia al insertar un movimiento. Los triggers actualizan el saldo e
  impiden modificar o borrar el historial.
- **Por qué:** la regla se cumple aunque falle la aplicación o alguien use otro programa.
- **Alternativa:** controlarlo solo desde Python.
- **Costo:** corregir exige otro movimiento, y migrar requiere permiso para crear triggers.

### Bloqueos explícitos con READ COMMITTED
- **Problema:** dos cajas pueden vender la última unidad a la vez.
- **Decisión:** cada operación bloquea las filas que usa, siempre en el mismo orden, y reintenta
  si MySQL detecta un interbloqueo.
- **Por qué:** el stock se valida sobre el dato vigente y el orden fijo evita esperas cruzadas.
- **Alternativa:** `SERIALIZABLE`, que bloquea más de lo necesario.
- **Costo:** hay que respetar el orden en cada operación nueva.

### Escrituras que se pueden repetir
- **Problema:** se corta la red al confirmar y no se sabe si la venta quedó registrada.
- **Decisión:** el navegador envía una clave por operación. Si se repite, el servidor devuelve el
  resultado original.
- **Por qué:** reintentar es seguro y no duplica ventas ni cobros.
- **Alternativa:** solo desactivar el botón, que no cubre un corte de red.
- **Costo:** una tabla más, con limpieza periódica.

### Dinero exacto
- **Problema:** el punto flotante acumula diferencias de centavos.
- **Decisión:** `Decimal` en Python, `DECIMAL` en MySQL y texto en el JSON, con un único módulo
  de redondeo.
- **Por qué:** pantalla, informe y base muestran el mismo importe.
- **Alternativa:** `float` con redondeo al mostrar.
- **Costo:** el navegador necesita su propia aritmética decimal.

### Las reservas se calculan
- **Problema:** un pedido compromete unidades que todavía están en el estante.
- **Decisión:** disponible = stock − pedidos reservados, calculado en el momento.
- **Por qué:** el stock sigue siendo lo que hay físicamente y no hay un segundo saldo que se
  pueda desajustar.
- **Alternativa:** guardar un contador de unidades reservadas.
- **Costo:** una consulta más al vender.

### El correo sale fuera de la transacción
- **Problema:** un servidor de correo lento dejaría bloqueada la base.
- **Decisión:** primero se registra el intento, después se envía y al final se anota el
  resultado: entregado, fallido o incierto.
- **Por qué:** una falla de correo no afecta las operaciones, y un envío incierto no se repite
  solo.
- **Alternativa:** enviar dentro de la misma operación.
- **Costo:** los casos inciertos necesitan que una persona los revise.

### Permisos mínimos en la base
- **Problema:** una falla en la aplicación podría dar acceso a toda la base.
- **Decisión:** cuentas separadas para la aplicación, las migraciones y los respaldos.
- **Por qué:** la cuenta de la aplicación no puede borrar el historial ni cambiar tablas.
- **Alternativa:** una sola cuenta con todos los permisos.
- **Costo:** la instalación tiene un paso más, y `flask stock verificar` lo controla.

### JavaScript sin framework
- **Problema:** el sistema se instala en equipos de terceros y tiene que durar sin mantenimiento
  constante.
- **Decisión:** módulos ES nativos, sin compilación ni librerías externas.
- **Por qué:** no hay nada que compilar en la instalación y permite una política de contenido
  estricta.
- **Alternativa:** una aplicación de una sola página con framework.
- **Costo:** componentes como tablas y diálogos se mantienen en el proyecto.

## Límites

Están en el [README](../README.md#límites). Además, no hubo una auditoría de seguridad externa.

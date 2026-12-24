# Prueba piloto en un comercio

Guía para probar el sistema en un negocio sin dejar el método actual. **Todavía no se hizo ningún
piloto:** esto es la preparación.

La licencia publicada permite solo evaluar con datos de prueba. Para usarlo en un negocio hace
falta antes un permiso por escrito de la titular.

## 1. Qué necesita el comercio

- Un solo lugar de venta o depósito. El sistema todavía no maneja varios.
- Una computadora con Windows 10 u 11 y un disco externo o una nube privada para los respaldos.
- Una persona responsable, con 15 minutos por día para el control.
- Un método actual que funcione: cuaderno, planilla u otro sistema.
- Emitir sus facturas por otro medio: el sistema no hace factura electrónica ni procesa pagos.

## 2. Carga inicial

1. Instalar y crear un usuario para cada persona, con su rol. Nadie comparte contraseña. Definir en
   Configuración el descuento máximo: sin eso, solo descuenta el administrador.
2. Empezar con una parte del negocio, por ejemplo un rubro de 50 a 200 productos.
3. Cargar productos con la plantilla de Excel y revisar la vista previa antes de confirmar.
   Los precios se escriben 1500,50 o 1.500,50; un precio como 1.500 se rechaza por ambiguo.
4. Contar la mercadería con el local cerrado y cargarla en *Conteo físico*, de a un sector: el conteo
   sin confirmar queda en esa pestaña y se pierde al cerrarla.
5. Si hay cuenta corriente, anotar la deuda inicial de cada cliente en la planilla de control. El
   sistema calcula la deuda desde las ventas que registra: no trae saldos anteriores.
6. Hacer un respaldo y copiarlo afuera.

## 3. Dos a cuatro semanas en paralelo

**El método actual sigue siendo el que vale.** Cada operación se anota en los dos lados.

| Semana | Objetivo |
|---|---|
| 1 | Ventas y stock del rubro elegido |
| 2 | Sumar compras, anulaciones y cuenta corriente |
| 3 y 4 | Todos los productos, si las dos primeras cerraron bien |

## 4. Control de cada día

Al cerrar, comparar el sistema con el método actual y completar la planilla:

- **Stock:** contar 10 productos, 5 de los más vendidos y 5 al azar.
- **Caja:** total vendido en efectivo y con cada medio de pago. El sistema no hace arqueo: el
  dinero se cuenta aparte.
- **Deuda:** saldo de los clientes que compraron a cuenta o pagaron ese día, más su deuda inicial.

Toda diferencia se investiga ese día y se anota la causa. No se ajusta el stock para que coincida
sin saber qué pasó; recién entonces se corrige con *Conteo físico*, con la causa como motivo.

## 5. Respaldos

- El respaldo es automático. Una vez por semana, copiarlo al disco externo.
- **Antes de empezar y una vez durante el piloto**, restaurar un respaldo en una base aparte y
  comparar productos, stock y ventas (`BACKUPS.md`). Nunca restaurar sobre la base en uso para
  probar.

## 6. Cuándo continuar y cuándo detenerse

| Continuar, si durante las últimas dos semanas | Detenerse de inmediato, si |
|---|---|
| Toda diferencia tuvo una causa conocida | Se pierde o cambia una venta ya registrada |
| Ninguna diferencia fue por un error del sistema | Un total o un saldo está mal y no se sabe por qué |
| La restauración de prueba salió bien | El respaldo falla o no se puede restaurar |
| Vender no demora más que antes, según quien atiende | Alguien ve datos que no le corresponden |
| La persona responsable quiere seguir | Atender se vuelve más lento y molesta a los clientes |

Con un error leve se corrige, se vuelve a probar y se cuentan otras dos semanas.

## 7. Volver atrás

Como el método actual nunca se dejó, alcanza con seguir usándolo:

1. Dejar de cargar en el sistema y anotar fecha y hora.
2. Exportar ventas, stock y movimientos a Excel, y hacer un último respaldo.
3. Entregar esos archivos al comercio y acordar qué se borra.
4. Desinstalar. Por defecto se conservan los datos (`INSTALADOR.md`).

## 8. Si algo falla

1. Seguir vendiendo con el método actual. No hace falta esperar.
2. Anotar la hora, qué se estaba haciendo y el mensaje. Una foto de la pantalla ayuda.
3. No repetir una venta sin mirar antes si quedó registrada en **Ventas**.
4. No borrar ni restaurar nada sin hablar con soporte.
5. Avisar por el medio acordado, sin mandar contraseñas ni datos de clientes.

## 9. Datos personales

- Cargar de los clientes solo lo necesario: con el nombre y un teléfono suele alcanzar.
- Los datos quedan en la computadora del comercio. Los respaldos también los contienen: guardarlos
  con el mismo cuidado.
- Para pedir ayuda, usar ejemplos ficticios. Si soporte tiene que ver datos reales, el comercio lo
  autoriza antes.
- En Argentina rige la Ley 25.326 de protección de datos personales. El comercio tiene que confirmar
  con un profesional qué obligaciones le corresponden.

## 10. Qué acordar por escrito

- Permiso de uso, fechas del piloto y que es una versión de prueba.
- Qué productos y qué personas participan.
- Que las decisiones y la facturación se basan en el método actual.
- Horario, medio y tiempo de respuesta del soporte.
- Quién hace, guarda y prueba los respaldos.
- Quién puede ver los datos, y qué se devuelve o se borra al terminar.
- Costo, si lo hay, y responsabilidad de cada parte ante una falla.
- Si se puede nombrar al comercio o mostrar resultados. Sin permiso, no.

Conviene que un profesional revise el acuerdo.

## Planilla de seguimiento

Una fila por día. «Dif.» es el sistema menos el método actual.

| Fecha | Productos contados | Con dif. de stock | Dif. de caja | Dif. de deuda | Causa | Respaldo | Fallas o demoras | Firma |
|---|---:|---:|---:|---:|---|:-:|---|---|
| | | | | | | | | |
| | | | | | | | | |
| | | | | | | | | |
| | | | | | | | | |
| | | | | | | | | |

**Cierre semanal:** ¿todas las diferencias tienen causa? · ¿el respaldo se copió afuera? · ¿se probó
restaurarlo? · ¿seguimos, corregimos o paramos?

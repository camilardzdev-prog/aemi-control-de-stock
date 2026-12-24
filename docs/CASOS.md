# Cuatro problemas resueltos

**Español** · [English](CASOS.en.md)

Problemas que se detectaron en este proyecto durante su revisión y sus pruebas, no en un negocio
en funcionamiento. Los ejemplos y las mediciones usan datos ficticios.

Las referencias públicas muestran que son problemas conocidos en la industria. Las empresas
nombradas no tienen relación con este proyecto.

| Caso | Riesgo | Solución |
|---|---|---|
| [1. Reintentar una venta](#1-reintentar-una-venta-podía-duplicarla) | Cobrar dos veces | Una clave por operación, hasta conocer el resultado |
| [2. Tres operaciones a la vez](#2-tres-operaciones-a-la-vez-se-bloqueaban-entre-sí) | Esperas y operaciones canceladas | Un único orden de bloqueo |
| [3. Informe lento](#3-el-informe-de-un-día-recorría-toda-la-historia) | Demora que crece con los años | Filtrar antes de agrupar |
| [4. Respaldo incompleto](#4-un-respaldo-incompleto-se-daba-por-bueno) | Descubrirlo al restaurar | Comprobar el contenido y ensayar la restauración |

## 1. Reintentar una venta podía duplicarla

**Problema.** Se venden 5 gaseosas, se corta la red y se vuelve a confirmar. La primera venta ya
estaba registrada, pero la pantalla responde «sin stock».

**Causa.** Ante ese error, el navegador generaba una clave nueva. Si se corregía la cantidad y se
confirmaba otra vez, el servidor recibía una operación distinta y registraba una segunda venta.

**Solución.** La clave se conserva hasta conocer el resultado. Si dos solicitudes iguales se
cruzan, la segunda recibe la venta ya registrada. Se descartó limitarse a desactivar el botón: no
cubre un corte de red. El costo es una tabla más, con limpieza periódica.

**Cómo se comprobó.** Una prueba envía la misma venta dos veces a la vez, con stock justo y
sobrante. Otra pierde la respuesta en un navegador real y reintenta. Siempre queda una sola venta.

**Código:** [idempotencia.py](../app/services/idempotencia.py) ·
[intenciones.js](../app/static/js/core/intenciones.js).
**Pruebas:** [test_reintentos_db.py](../tests/mysql/test_reintentos_db.py) ·
[sistema.e2e.mjs](../tests/js/sistema.e2e.mjs).

> **Referencia pública.** [Stripe](https://stripe.com/blog/idempotency) explica la técnica: si no se
> sabe si una operación llegó a completarse, una clave única permite reintentarla sin repetir su
> efecto. Como ejemplo de lo que cuesta pagar dos veces, en la Navidad de 2021 Santander UK duplicó
> unas 75.000 transferencias, por unos 130 millones de libras. No fue por un reintento: el banco lo
> atribuyó a una falla al agendar los pagos
> ([RTÉ](https://www.rte.ie/news/business/2021/1230/1269219-santander-uks-christmas-mistake/)).

## 2. Tres operaciones a la vez se bloqueaban entre sí

**Problema.** Al mismo tiempo, una caja vende a crédito a un cliente, otra le cobra y una tercera
anula una venta suya anterior.

**Causa.** Cada operación tomaba los datos en distinto orden. La venta tenía el producto y esperaba
al cliente; el cobro tenía al cliente y esperaba la venta; la anulación tenía la venta y esperaba
el producto. MySQL cortaba el círculo cancelando una. El sistema la reintentaba, así que no se
perdían datos, pero se sumaban demoras y dependía de que el reintento alcanzara.

**Solución.** Las tres respetan el mismo orden: productos, cliente, ventas. El reintento queda
como segunda defensa. Se descartó el aislamiento `SERIALIZABLE`, que bloquea más de lo necesario.
El costo es respetar ese orden en cada operación nueva.

**Cómo se comprobó.** Una prueba fuerza el cruce de las tres y exige que ninguna se cancele por
concurrencia.

**Código:** [ventas.py](../app/services/ventas.py) · [cuentas.py](../app/services/cuentas.py).
**Prueba:** [test_politicas_db.py](../tests/mysql/test_politicas_db.py).

> **Referencia pública.** El
> [manual de MySQL](https://dev.mysql.com/doc/refman/8.4/en/innodb-deadlocks-handling.html)
> recomienda operar siempre en el mismo orden, usar transacciones cortas y estar preparado para
> reintentar.

## 3. El informe de un día recorría toda la historia

**Problema.** Pedir las ventas de hoy tardaba casi lo mismo que pedir las del mes. Con 30 ventas en
el día, MySQL leía los 180.000 renglones guardados.

**Causa.** Una subconsulta sumaba los renglones de cada venta y recién después se filtraba por
fecha. La fecha está en otra tabla, así que MySQL no podía aplicar ese filtro dentro de la
subconsulta.

**Solución.** El período se filtra también adentro, antes de agrupar. La alternativa, guardar
totales por día, obliga a mantenerlos sincronizados. El costo es repetir la condición de fecha en
la consulta.

**Cómo se comprobó.** Se comparó el plan de ejecución y el tiempo de las dos versiones con los
mismos datos: 60.000 ventas ficticias, en MySQL 8.4.9 y una computadora de escritorio (Ryzen 7
5700G, Windows 11). Los resultados fueron idénticos. Mediana de 15 ejecuciones y, entre paréntesis,
el mínimo y el máximo:

| Período | Antes | Después |
|---|---:|---:|
| 1 día | 195 ms (194 a 201) | 1,1 ms (1,1 a 1,3) |
| 30 días | 204 ms (203 a 208) | 14 ms (14 a 15) |

Es el tiempo de la consulta, no el de la pantalla completa. Se repite con
`python devtools/medir_informe.py`, que crea una base temporal, la carga siempre con los mismos datos
y la borra al terminar. En otro equipo los tiempos cambian. Las pruebas automáticas controlan los
importes, no el tiempo.

**Código:** [informes.py](../app/services/informes.py).
**Prueba:** [test_informes_db.py](../tests/mysql/test_informes_db.py).

> **Referencia pública.** El
> [manual de MySQL](https://dev.mysql.com/doc/refman/8.4/en/derived-condition-pushdown-optimization.html)
> explica que un filtro externo se puede aplicar antes de agrupar cuando usa las columnas de
> agrupación de la subconsulta. Acá se agrupaba por venta y se filtraba por fecha.

## 4. Un respaldo incompleto se daba por bueno

**Problema.** El respaldo termina sin errores y se guarda. Meses después se restaura, se vende una
unidad y el stock no baja.

**Causa.** El stock se actualiza con triggers de la base. Si a la cuenta de respaldos le falta un
permiso, `mysqldump` los omite sin fallar. El control solo contaba tablas y buscaba la línea final.

**Solución.** Antes de guardar el archivo se comprueba que estén todas las tablas, todos los
triggers y la versión del esquema. Si falta algo, se rechaza y se explica qué. El costo es
mantener la lista de triggers esperados. Revisar el archivo no reemplaza restaurarlo, por eso
también se ensaya.

**Cómo se comprobó.** Hay pruebas con archivos truncados, sin triggers o con uno de menos. Otra
restaura un respaldo en una base temporal, registra un movimiento y comprueba el saldo.

**Código:** [respaldo.py](../app/services/respaldo.py) · [esquema.py](../app/services/esquema.py).
**Pruebas:** [test_respaldo.py](../tests/unit/test_respaldo.py) ·
[test_restauracion_db.py](../tests/mysql/test_restauracion_db.py).

> **Referencia pública.** En 2017, GitLab borró por error datos de producción y descubrió recién
> entonces que sus respaldos diarios no se estaban generando: usaban una versión incompatible de la
> herramienta y los avisos por correo eran rechazados
> ([informe de GitLab](https://about.gitlab.com/blog/postmortem-of-database-outage-of-january-31/)).
> Es una analogía: allá el respaldo diario no se generaba; acá se aceptaba uno incompleto.

---

Las pruebas están en el repositorio y no forman parte del paquete que recibe un negocio. Las demás
decisiones técnicas están en la [presentación](PRESENTACION.md).

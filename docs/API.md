# API REST — convenciones

Base: `/api/v1`. Todas las respuestas son JSON (UTF-8). La API es privada: todas
las rutas, salvo `GET /api/v1/health`, requieren sesión iniciada.

## Respuestas

| Caso | Forma |
|---|---|
| Un recurso | `{"data": {...}}` |
| Una lista | `{"data": [...], "meta": {"pagina", "por_pagina", "total", "paginas"}}` |
| Error | `{"error": {"code", "message", "details"?, "request_id"}}` |

- Fechas y horas: ISO-8601 en UTC con `Z` (`"2026-11-23T15:30:00Z"`).
- Importes: texto decimal exacto (`"1500.50"`), nunca número de punto flotante.
- Cada respuesta incluye el header `X-Request-ID`; el mismo valor aparece en los errores
  y en el log del servidor, para rastrear un problema sin exponer detalles internos.

## Listados

`?pagina=1&por_pagina=25&orden=-fecha,nombre`

- `pagina` ≥ 1; `por_pagina` entre 1 y 100 (por defecto 25).
- `orden`: campos separados por coma; `-` delante = descendente. Solo se aceptan los
  campos que cada listado declara; cualquier otro devuelve 422.

## Códigos de error

| HTTP | `code` | Significado |
|---|---|---|
| 400 | `csrf_invalido` | Falta o venció el token CSRF (header `X-CSRFToken`) |
| 401 | `no_autenticado` | Sesión inexistente o vencida |
| 403 | `permiso_denegado` | El rol no permite la acción |
| 404 | `no_encontrado` | El recurso no existe |
| 409 | `duplicado` | Ya existe un registro con esa clave única (`details.restriccion`) |
| 409 | `clave_idempotencia_reutilizada` | La clave ya se usó con otros datos |
| 409 | `ya_instalado`, `stock_sin_movimiento`, `inmutable`, `venta_anulada`, … | Regla de negocio protegida por la base de datos |
| 422 | `validacion`, `restriccion_violada`, `clave_idempotencia_invalida`, … | Datos inválidos (`details.campos`) |
| 429 | `demasiados_intentos` | Límite de intentos superado |
| 500 | `error_interno` | Error inesperado (detalle solo en el log, por `request_id`) |

## Idempotencia de escrituras

Las operaciones que crean o modifican datos exigen el header `Idempotency-Key`
(8 a 80 caracteres: letras, dígitos, `-`, `_`, `:`; se recomienda un UUID).

- El cliente genera **una clave por intención** (por ejemplo, al abrir el formulario de
  venta) y la reenvía si tiene que reintentar (corte de red, doble clic).
- Misma clave y mismos datos: se devuelve la respuesta original con el header
  `Idempotent-Replayed: true`, **sin** repetir la operación.
- Misma clave con otros datos: `409 clave_idempotencia_reutilizada`.
- El orden de las claves del JSON no importa.

## Endpoints disponibles

| Método y ruta | Acceso | Descripción |
|---|---|---|
| `GET /api/v1/health` | público | Estado del servicio y de la base |
| `POST /api/v1/auth/login` | público | `{email, password}` → datos de la sesión y nuevo `csrf_token` |
| `POST /api/v1/auth/logout` | sesión | Cierra la sesión en todos los dispositivos |
| `GET /api/v1/auth/sesion` | sesión | Usuario actual y sus permisos |
| `POST /api/v1/auth/cambiar-password` | sesión | `{actual, nueva}`; cierra las demás sesiones |
| `GET /api/v1/usuarios` | `usuarios.administrar` | Listado (`q`, `rol`, `activo`, paginación, `orden`) |
| `GET /api/v1/usuarios/{id}` | `usuarios.administrar` | Detalle |
| `POST /api/v1/usuarios` | `usuarios.administrar` | Alta (idempotente) |
| `PATCH /api/v1/usuarios/{id}` | `usuarios.administrar` | `nombre`, `rol`, `activo` (idempotente) |
| `POST /api/v1/usuarios/{id}/password` | `usuarios.administrar` | Restablece la contraseña y cierra sus sesiones |

| `GET /api/v1/categorias` | `productos.ver` | Listado con `productos_activos` (`q`, `activo`) |
| `GET /api/v1/categorias/{id}` | `productos.ver` | Detalle |
| `POST /api/v1/categorias` | `categorias.editar` | Alta (idempotente) |
| `PATCH /api/v1/categorias/{id}` | `categorias.editar` | `nombre`, `descripcion`, `activo` |
| `GET /api/v1/productos` | `productos.ver` | Listado: `q` (palabras del nombre o la descripción, prefijo de SKU o código de barras exacto; ver *Búsqueda*), `categoria_id`, `estado` (`agotado`, `bajo`), `activo` (`1`, `0`, `todos`), `orden` (`nombre`, `creado_en`, `stock`) |
| `GET /api/v1/productos/{id}` | `productos.ver` | Detalle con variantes |
| `POST /api/v1/productos` | `productos.editar` | Alta con variantes y `stock_inicial` (idempotente) |
| `PATCH /api/v1/productos/{id}` | `productos.editar` | `nombre`, `descripcion`, `categoria_id`, `activo`, `tiene_variantes: true` |
| `POST /api/v1/productos/{id}/variantes` | `productos.editar` | Nueva variante (solo productos con variantes) |
| `GET /api/v1/variantes` | `productos.ver` | Buscador rápido: `q` (obligatorio, hasta 100 caracteres), `con_stock` (`0`, `1`), `limite` (1–50, por defecto 20). Variantes activas de productos activos, cada una con `producto` (`id`, `nombre`, `imagen_url`); costos solo con `productos.ver_costos`. Orden: código exacto, prefijo de SKU, nombre por relevancia. Con `ids` (hasta 50, separados por coma) en lugar de `q` devuelve esas variantes |
| `GET /api/v1/variantes/{id}` | `productos.ver` | Detalle de variante |
| `PATCH /api/v1/variantes/{id}` | `productos.editar` | `sku`, `codigo_barras`, `atributos`, precios, `stock_minimo`, `activo` |
| `POST /api/v1/productos/{id}/imagen` | `productos.editar` | `multipart/form-data`, campo `imagen` (JPEG/PNG/WEBP) |
| `DELETE /api/v1/productos/{id}/imagen` | `productos.editar` | Quita la imagen |
| `GET /api/v1/archivos/productos/{archivo}` | `productos.ver` | Imagen (solo con sesión) |
| `GET /api/v1/archivos/negocio/{archivo}` | sesión | Logo del negocio |

| `POST /api/v1/movimientos` | según el tipo¹ | Lote `{tipo, motivo, items: [{variante_id, cantidad}]}` (idempotente, todo o nada). `reservas_comprometidas`: variantes que quedaron con menos stock que lo reservado |
| `POST /api/v1/movimientos/conteo` | `stock.ajustar` | `{variante_id, cantidad_contada, motivo}` → ajuste por la diferencia (también informa `reservas_comprometidas`) |
| `POST /api/v1/movimientos/conteos` | `stock.ajustar` | `{motivo, items: [{variante_id, cantidad_contada, stock_visto}]}`, de 1 a 200, todo o nada. 409 `stock_cambio` si alguno ya no tiene el stock que se vio al contarlo |
| `GET /api/v1/movimientos` | `movimientos.ver` | Historial: `tipo` (lista separada por comas), `producto_id`, `variante_id`, `usuario_id`, `q`, `desde`, `hasta` (AAAA-MM-DD, hora del negocio), `orden` (`fecha`, `id`, `cantidad`) |
| `GET /api/v1/movimientos/{id}` | `movimientos.ver` | Detalle |
| `GET /api/v1/stock/conciliacion` | `movimientos.ver` | `ok` y diferencias entre stock y movimientos |

| `POST /api/v1/ventas` | `ventas.registrar` | `{items: [{variante_id, cantidad}], metodo_pago, descuento?, cliente_nombre?, total_esperado?}` (Idempotency-Key UUID). 422 `descuento_excedido` si supera el tope configurado y `descuento_sin_definir` si no hay tope (salvo con `precios.editar`) |
| `GET /api/v1/ventas` | `ventas.ver` | Listado: `estado`, `metodo_pago`, `usuario_id`, `numero`, `q` (cliente), `semanas` (últimas N semanas) o `desde`/`hasta`, `orden` |
| `GET /api/v1/ventas/{id}` | `ventas.ver` | Detalle (costos y margen solo con `productos.ver_costos`) |
| `POST /api/v1/ventas/{id}/anular` | `ventas.anular` | `{motivo}` → movimientos compensatorios |
| `GET /api/v1/proveedores` | `proveedores.ver` | Listado (`q`: nombre, razón social o CUIT; `activo`) |
| `GET /api/v1/proveedores/{id}` | `proveedores.ver` | Detalle con productos asociados (resumen de compras con `compras.ver`) |
| `POST /api/v1/proveedores` | `proveedores.editar` | Alta |
| `PATCH /api/v1/proveedores/{id}` | `proveedores.editar` | Edición / `activo` |
| `POST /api/v1/proveedores/{id}/productos` | `proveedores.editar` | `{producto_id, codigo_proveedor?}` |
| `DELETE /api/v1/proveedores/{id}/productos/{producto_id}` | `proveedores.editar` | Desasociar |
| `POST /api/v1/compras` | `compras.registrar` | `{proveedor_id, nro_comprobante?, notas?, actualizar_costos?, items: [{variante_id, cantidad, costo_unitario}]}` (Idempotency-Key UUID) |
| `GET /api/v1/compras` | `compras.ver` | Listado: `proveedor_id`, `nro_comprobante`, `estado`, `semanas` o `desde`/`hasta`, `orden` |
| `POST /api/v1/compras/{id}/anular` | `compras.anular` | `{motivo}`. Devuelve al proveedor lo que entró (movimientos `devolucion_proveedor` con referencia a la compra). Todo o nada: `409 stock_insuficiente` con `details.items` (`sku`, `comprado`, `disponible`) si parte ya salió; `409 compra_ya_anulada` |
| `GET /api/v1/compras/{id}` | `compras.ver` | Detalle con costos |

| `GET /api/v1/dashboard` | `productos.ver` | Indicadores; bloques según permisos (`dias`, 1–366, por defecto 30). `ventas.serie` y `ventas.serie_anterior` traen un punto por día del período y del anterior de igual duración |
| `GET /api/v1/alertas` | `productos.ver` | `tipo` (`todas`, `agotado`, `bajo`), `categoria_id`, paginación |
| `GET /api/v1/informes/inventario` | `informes.ver` | Por variante + `totales` (`categoria_id`, `incluir_inactivos=1`, `orden`) |
| `GET /api/v1/informes/movimientos` | `informes.ver` | `resumen` por tipo + detalle por variante (`desde`, `hasta`, `categoria_id`) |
| `GET /api/v1/informes/ventas` | `informes.ver` | Totales, anuladas y `serie` (`agrupar`: `dia`, `mes`, `metodo_pago`, `usuario`) |
| `GET /api/v1/informes/mas-vendidos` | `informes.ver` | `por` (`unidades`, `importe`), `limite` (1–100) |
| `GET /api/v1/informes/valor-inventario` | `informes.ver` + `productos.ver_costos` | Por categoría; `al=AAAA-MM-DD` reconstruye las unidades a esa fecha |

| `GET /api/v1/exportaciones/{informe}` | `informes.exportar` | `informe`: `inventario`, `movimientos`, `ventas`, `mas-vendidos`, `valor-inventario`, `productos`; `formato` (`xlsx`, `csv`), `separador` (`,`, `;`) y los mismos filtros del listado |
| `GET /api/v1/importaciones/plantilla` | `importacion.ejecutar` | Plantilla (`formato`: `xlsx` con instrucciones, o `csv`) |
| `POST /api/v1/importaciones` | `importacion.ejecutar` | `multipart`: `archivo`, `crear_categorias` → vista previa (no escribe productos). Una fila idéntica a lo guardado cuenta en `filas_sin_cambios`: no se toca, ni su stock. Importes: `1000,50`, `1000.50` y `1.000,50`; `1.000` es un error |
| `POST /api/v1/importaciones/{id}/confirmar` | `importacion.ejecutar` | `multipart`: el **mismo** `archivo`, `crear_categorias`, `omitir_filas_con_error` |
| `POST /api/v1/importaciones/{id}/descartar` | `importacion.ejecutar` | Descarta la vista previa |
| `GET /api/v1/importaciones` | `importacion.ejecutar` | Historial |
| `GET /api/v1/importaciones/{id}` | `importacion.ejecutar` | Detalle con errores por fila |

Períodos: `desde`/`hasta` en formato AAAA-MM-DD, en la hora del negocio, máximo 3 años;
por defecto, los últimos 30 días. Con `categoria_id`, el informe de ventas suma los ítems
de esa categoría antes de descuentos (el descuento corresponde a la venta completa).

¹ `entrada_compra` requiere `compras.registrar`; `ajuste_positivo`, `ajuste_negativo`,
`perdida`, `danado`, `devolucion_cliente` y `devolucion_proveedor` requieren
`stock.ajustar`. `stock_inicial`, `salida_venta` y `anulacion_venta` no se cargan a mano.

Las respuestas nunca incluyen el hash de la contraseña ni datos internos de sesión.
`precio_compra`, `margen` y `margen_porcentaje` solo se incluyen con `productos.ver_costos`.
El stock (`stock_actual`) es de solo lectura: cambia únicamente con movimientos.

## Operativa mayorista (esquema 0003)

Ninguno de estos endpoints devuelve costos ni márgenes. Cantidades siempre en unidades
base; un ítem puede venir como `{variante_id, cantidad}` o como
`{variante_id, presentacion_id, cantidad_presentacion}` (bultos: se convierte con el factor
entero de la presentación). El cliente nunca envía precios.

| Endpoint | Permiso | Descripción |
|---|---|---|
| `GET /api/v1/clientes` | `clientes.ver` | `q` (nombre, razón social o CUIT), `condicion`, `activo` |
| `GET /api/v1/clientes/{id}` | `clientes.ver` | Ficha; `saldo` con `cuentas.ver`; `pedidos_abiertos` |
| `POST`/`PATCH /api/v1/clientes[/{id}]` | `clientes.editar` | `nombre`, `razon_social`, `cuit` (validado, único), `telefono`, `email`, `direccion`, `condicion` (`contado`/`cuenta_corriente`), `limite_credito`, `lista_precio_id`, `notas`, `activo` |
| `GET /api/v1/clientes/{id}/cuenta` | `cuentas.ver` | Saldo, crédito disponible, ventas pendientes y movimientos con saldo acumulado |
| `GET /api/v1/listas-precios` | `productos.ver` | Listas con cantidad de escalas |
| `POST`/`PATCH /api/v1/listas-precios[/{id}]` | `precios.editar` | `nombre`, `descripcion`, `activo` |
| `GET /api/v1/listas-precios/{id}/escalas` | `productos.ver` | Escalas con producto, SKU y precio base |
| `PUT /api/v1/listas-precios/{id}/escalas` | `precios.editar` | `{variante_id, cantidad_minima, precio}`: crea o reemplaza |
| `DELETE /api/v1/listas-precios/{id}/escalas/{escala_id}` | `precios.editar` | Quita una escala |
| `GET /api/v1/variantes/{id}/presentaciones` | `productos.ver` | `activas=1` opcional |
| `POST /api/v1/variantes/{id}/presentaciones` | `productos.editar` | `{nombre, factor (2..100000), codigo_barras?}` |
| `PATCH /api/v1/presentaciones/{id}` | `productos.editar` | `nombre`, `codigo_barras`, `activo` (el factor no cambia: se crea otra) |
| `POST /api/v1/ventas/cotizar` | `ventas.registrar` o `pedidos.registrar` | `{items, cliente_id?, lista_id?}` -> precio por línea (`origen_precio`: base, lista), subtotal y disponible (stock − reservas). No guarda nada |
| `GET /api/v1/pedidos` | `pedidos.ver` | `estado`, `cliente_id`, `semanas` o `desde`/`hasta`. Cada fila indica `vencido` |
| `GET /api/v1/pedidos/{id}` | `pedidos.ver` | Detalle con ítems (`activo`), stock actual y `vencido` |
| `GET /api/v1/pedidos/{id}/cotizacion` | `pedidos.registrar` | Importe con los precios de hoy (lo que cobraría `recalcular`), junto al presupuestado. No guarda nada |
| `POST /api/v1/pedidos` | `pedidos.registrar` | `{items, cliente_id?, lista_id?, valido_hasta?, reservar?, notas?, total_esperado?}` (Idempotency-Key UUID). 409 `total_cambio` si el importe ya no es ese |
| `POST /api/v1/pedidos/{id}/reservar` · `/liberar` | `pedidos.registrar` | Reserva o libera el stock (409 si no alcanza) |
| `POST /api/v1/pedidos/{id}/convertir` | `pedidos.registrar` + `ventas.registrar` | `{metodo_pago, total_esperado, descuento?, recalcular?}` -> venta. `total_esperado` es obligatorio: el importe final que aceptó quien confirma; si no coincide, 409 `total_cambio` y el pedido no se toca. 409 `presupuesto_vencido` si venció y no se pide `recalcular`; 409 `stock_insuficiente` |
| `POST /api/v1/pedidos/{id}/cancelar` | `pedidos.registrar` | `{motivo}` |
| `GET /api/v1/cobros` | `cuentas.ver` | `cliente_id`, `estado`, `semanas` o `desde`/`hasta` |
| `POST /api/v1/cobros` | `cobros.registrar` | `{cliente_id, importe, metodo_pago, referencia?, notas?, imputaciones?}`; sin imputaciones se aplica a las ventas más antiguas (Idempotency-Key UUID) |
| `POST /api/v1/cobros/{id}/anular` | `cobros.anular` | `{motivo}`: la deuda vuelve a quedar pendiente |

Ventas: `POST /api/v1/ventas` acepta además `cliente_id` (se aplica su lista de precios),
`lista_id` (a mano, solo con `precios.editar`) y `metodo_pago: "cuenta_corriente"` (requiere
`ventas.credito`, cliente con condición cuenta corriente y respeta su límite de crédito: 409
`limite_credito_excedido`). Una venta a cuenta corriente con cobros imputados no se anula
(409 `venta_con_cobros`). `stock_insuficiente` informa `stock`, `reservado` y `disponible`.

## Análisis (panel BI)

| Endpoint | Permiso | Descripción |
|---|---|---|
| `GET /api/v1/analisis/ventas` | `informes.ver` | `desde`, `hasta`, `agrupar` (`dia` hasta 6 meses, `semana`, `mes`): serie del período, serie del período anterior de igual duración, totales y variaciones %. Costo, margen y margen % solo con `productos.ver_costos` |
| `GET /api/v1/analisis/participacion` | `informes.ver` | Por categoría (importe de líneas, antes de descuentos, con %) y por medio de pago (total de cada venta) |
| `GET /api/v1/analisis/baja-rotacion` | `informes.ver` | `dias` (7..730), `limite`: variantes activas con stock sin ventas en ese plazo; `valor_costo` solo con costos |
| `GET /api/v1/analisis/inventario` | `informes.ver` | Por categoría: variantes, unidades, agotadas y stock bajo; valor a costo y a venta solo con costos |

Todo en la zona horaria del negocio y solo con ventas confirmadas.

## Correo y resumen diario

| Endpoint | Permiso | Descripción |
|---|---|---|
| `POST /api/v1/configuracion/correo/prueba` | `configuracion.administrar` | `{"para": email}`. Correo de prueba según `MAIL_MODO` (idempotente, máximo 5 por minuto). Errores con `code`: `credenciales_invalidas`, `requiere_password_aplicacion`, `limite_envios`, `sin_conexion_smtp`, `error_tls`, `remitente_rechazado`, `destinatario_rechazado`, `envio_real_bloqueado` |
| `GET /api/v1/configuracion/resumen-diario` | `configuracion.administrar` | `activo`, `destinatarios` y `audiencias` (`con_costos` / `sin_costos` según el rol actual) |
| `PUT /api/v1/configuracion/resumen-diario` | `configuracion.administrar` | `activo`, `destinatarios` (solo emails de usuarios activos) |
| `GET /api/v1/resumen-diario/vista-previa` | `configuracion.administrar` | `fecha` opcional (AAAA-MM-DD, por defecto ayer): un mensaje por audiencia |
| `GET` · `PUT /api/v1/configuracion/politicas` | `configuracion.administrar` | `descuento_maximo_porcentaje` (0 a 100 o `null` = sin definir: solo descuenta quien tiene `precios.editar`) y `liberar_reservas_vencidas` |
| `POST /api/v1/resumen-diario/enviar` | `configuracion.administrar` | `{"fecha"?, "forzar"?}`; sin `forzar`, llega solo a quienes falta (ver «Reintentos de correo») |

| `GET /api/v1/configuracion/negocio` | `configuracion.administrar` | `negocio` (`nombre`, `cuit`, `logo_url`) y `moneda` (`codigo`, `simbolo`, separadores) |
| `PUT /api/v1/configuracion/negocio` | `configuracion.administrar` | `{nombre, cuit?}` (CUIT validado). Auditado con antes/después |
| `POST /api/v1/configuracion/negocio/logo` | `configuracion.administrar` | `multipart/form-data`, campo `imagen` (JPEG/PNG/WEBP). Se recodifica a WEBP de hasta 512 px y reemplaza el anterior. Auditado |
| `DELETE /api/v1/configuracion/negocio/logo` | `configuracion.administrar` | Quita el logo y borra el archivo. Auditado |
| `PUT /api/v1/configuracion/moneda` | `configuracion.administrar` | `{codigo (ISO 4217), simbolo}`. Solo cambia cómo se muestran los importes. Auditado |
| `GET /api/v1/auditoria` | `auditoria.ver` | `semanas` o `desde`/`hasta`, `accion` (prefijo), `entidad`, `entidad_id`, `usuario_id`. Sin `productos.ver_costos`, los costos aparecen como `[oculto: …]` |

`GET /api/v1/configuracion/correo` informa además `proveedor` (`gmail` si corresponde),
`envio_real_permitido` y `advertencias` (remitente distinto de la cuenta, contraseña que no
parece de aplicación, puerto y seguridad incompatibles). Nunca devuelve la contraseña.

## Búsqueda

`GET /api/v1/variantes?q=` y el filtro `q` de `GET /api/v1/productos` buscan por tres
caminos, cada uno con su índice (nunca `LIKE '%texto%'`, que recorre la tabla completa):

- **Código de barras**: coincidencia exacta.
- **SKU**: por prefijo (`REM-00` encuentra `REM-0012-M`).
- **Nombre y descripción**: índice FULLTEXT. Cada palabra se busca como comienzo de
  palabra y todas deben aparecer, en cualquier orden y sin importar tildes ni mayúsculas
  (`azul rem` encuentra "Remera de algodón azul").

Límites del índice FULLTEXT de MySQL con su configuración por defecto: las palabras de
menos de 3 letras y las palabras vacías de su lista (en inglés: "the", "with"...) se
ignoran. Si el texto no tiene ninguna palabra útil (por ejemplo `ab`), el nombre se busca
por prefijo. Un fragmento del medio de una palabra (`mera` dentro de "Remera") no coincide.

## Concurrencia

Las transacciones que chocan con otras (deadlock o espera de bloqueo agotada) se
reintentan automáticamente hasta 3 veces. Si aun así no se puede completar, la operación
no se aplica y se informa el error; nunca queda a medias.

## Reintentos de correo

Conservá la misma Idempotency-Key ante una respuesta perdida. La aplicación confirma
la reserva en MySQL antes de despachar, sin mantener la transacción abierta durante SMTP.
Si el envío ya terminó se devuelve el resultado original. Si sigue pendiente o se perdió
la confirmación, se devuelve 409 con el código correo_pendiente. Comprobá la entrega en el
proveedor o en instance/correos antes de autorizar un nuevo envío con otra clave.
La protección de la clave dura hasta la depuración configurada de idempotencia.

La cola se procesa dentro de la petición. La reserva es persistente y el mensaje se
mantiene en memoria. Si se interrumpe el proceso no se reenvía automáticamente.

El resultado depende de lo que se sepa de la entrega (campo `estado` de cada envío):

| `estado` | Qué pasó | Reintento |
|---|---|---|
| `enviado` | El servidor aceptó el mensaje para todos | No hace falta |
| `parcial` | Rechazó algunas direcciones: `rechazados` trae `email` y `codigo` SMTP | Resumen diario: el siguiente envío va solo a los rechazados |
| `fallido` | Rechazado o cortado **antes** de transmitir el mensaje: no lo recibió nadie | Seguro, incluso con la misma Idempotency-Key |
| `incierto` | Se cortó al transmitir o antes de la respuesta final: puede haber llegado | Nunca automático. 503 `entrega_incierta` y luego 409 `correo_pendiente` |
| `archivado` / `desactivado` | `MAIL_MODO` no envía | — |

Si ningún mensaje salió, la respuesta es el error; si salió alguno, es 200 con el detalle de
cada uno en `envios`. Un error al cerrar la conexión (QUIT) después de la aceptación no
cuenta como fallo.

El resumen diario guarda el resultado por persona apenas termina cada correo. Volver a
enviarlo alcanza a quienes falta con fallo confirmado; no a quienes lo recibieron ni a los
inciertos (`omitidos_sin_confirmar`). Si no queda nadie, responde `enviado: false` con
`motivo` y `puede_forzar: true`; `forzar` (o `--forzar`) reenvía a todos.

`flask stock avisar-stock` envía el aviso una vez por día, aunque se ejecute dos veces a la
vez; `--forzar` lo repite. El botón de Configuración y `flask stock probar-correo` son
pedidos explícitos: cada uno es un envío nuevo. El aviso detalla hasta 500 productos, dice
cuántos faltan y cuenta el total; los pedidos a proveedores van completos.

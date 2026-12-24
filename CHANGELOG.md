# Changelog

Formato basado en *Keep a Changelog*; versionado semántico.

## [Sin publicar]

### Nombre del producto
- Pasa a llamarse **Aemi Control de Stock** en pantallas, correos, consola y documentos. Se
  define en `app/marca.py`. La base, el comando `flask stock`, las tareas programadas y la
  carpeta conservan su nombre: las instalaciones existentes no cambian.
- Las planillas exportadas se descargan como `aemi_<informe>_<fecha>`.

### Documentación
- `docs/PILOTO.md`: cómo preparar una prueba en un comercio, con una planilla de seguimiento. Todavía
  no se hizo ninguna.
- `docs/CASOS.md`: cuatro problemas del proyecto, con su causa, solución, prueba y una
  referencia pública.
- README más corto: problema, tecnologías, casos, instalación, pruebas y límites. El detalle pasó
  a `docs/ARQUITECTURA.md`.
- El README muestra el recorrido de una venta, en `docs/capturas/venta.gif`.
- Página de presentación en español e inglés para GitHub Pages, en `sitio/`.
- README y casos también en inglés: `README.en.md` y `docs/CASOS.en.md`.
- Capturas nuevas, con ventas ficticias de dos meses e ilustraciones hechas para el proyecto.

### Mensajes y formularios
- Los errores de los formularios se muestran en español y junto al dato que falló.
- «1.500» en un importe explica que hay que escribirlo sin el punto de los miles.
- Si vence la sesión con una venta, un pedido, una compra o un movimiento a medio cargar, al ingresar
  de nuevo en la misma pestaña se recupera, con los precios y el stock actualizados. Si la operación
  pudo haberse registrado, no se repite. Se borra al confirmarla, descartarla, cerrar sesión o
  ingresar con otra cuenta.
- Una cantidad vacía, en cero, negativa o con decimales ya no se cambia sola por otra: queda como se
  escribió, con el motivo, y no se puede confirmar hasta corregirla.
- Guardar un precio de venta en $ 0 pide confirmación, y al vender ese producto la fila avisa que se
  entrega sin cargo.
- En Movimientos, el código de un bulto suma todas sus unidades en lugar de una.
- Recargar o cerrar la página con una venta, un pedido, una compra o un movimiento a medio cargar
  pide confirmación.
- Al quitar una variante de un producto nuevo, los errores quedan en la variante que corresponde.
- Un comprobante de compra repetido indica en qué compra está. Si esa compra se anuló, explica cómo
  volver a cargarlo.
- La importación nombra las columnas que faltan, sobran o están repetidas, y al elegir otro archivo
  ya no ofrece confirmar la revisión del anterior.
- La página de error usa el diseño del sistema y ofrece volver al inicio.
- Los números de comprobante se ven en una sola línea en Pedidos y Compras.

### Conteo físico
- Pantalla nueva para quien puede ajustar stock: se busca o escanea, se carga lo contado, se ve la
  diferencia y se confirma con un motivo. Queda en Movimientos y en Auditoría, también lo que coincide.
- Se puede vender durante el conteo. Si un producto se movió, no se ajusta ninguno y se pide contar de
  nuevo solo ese. El conteo sin confirmar se recupera si vence la sesión.
- El motivo de un conteo admite 240 caracteres: uno más largo no entraba en el movimiento.

### Importación y exportación
- El catálogo exportado se puede volver a importar sin editarlo, en Excel y en CSV. Lo que ya está
  cargado igual no se duplica ni cambia su stock; lo que tiene otro dato se informa y no se modifica.
- La importación acepta 1000,50, 1000.50 y 1.000,50. Un importe como 1.000 no se adivina: pide
  escribirlo sin el punto. La revisión muestra los importes que leyó y avisa de los precios en cero.
- Un importe con los miles mal agrupados, como 1.5,50, se marca en vez de leerse como 15,50.

### Permisos
- Si no hay un descuento máximo definido, solo el administrador puede aplicar descuentos. Antes
  cualquiera que vendiera podía llegar al 100 %. **Al actualizar:** para que los empleados sigan
  descontando, definí el máximo en Configuración → Políticas comerciales.
- Configuración muestra con palabras quién puede descontar y cuánto, y Ventas y Pedidos lo indican
  junto al campo. La instalación pregunta el máximo, que es opcional.
- Se quita `backups.administrar`, que no habilitaba nada: los respaldos se hacen con
  `flask stock backup`.

### Instalación y entrega
- `flask stock instalar` vuelve a pedir solo el dato que falló, avisa en español si las contraseñas
  no coinciden y muestra bien los colores en la consola clásica de Windows.
- Instalador y desinstalador para Windows, en `instalador/`. Crea un MySQL propio, las claves, el
  arranque automático y el respaldo diario. Se puede repetir, y al desinstalar conserva los datos.
  Falta probarlo en una computadora limpia (`docs/INSTALADOR.md`).
- `LICENSE` permite leer, instalar y ejecutar el sistema para evaluarlo. El paquete para un
  negocio exige una licencia comercial.
- `flask stock verificar` distingue una tabla que falta de una que la cuenta de la aplicación
  no puede ver por falta de permisos, y sigue con el respaldo y los permisos en lugar de cortar.
- Un respaldo hecho antes de una migración se informa como tal («es del esquema 0001») y pide
  hacer uno nuevo.
- Las migraciones se niegan a correr si una prueba no indicó su base temporal: antes usaban la
  base de `instance/.env`.
- El paquete de entrega lleva solo las capturas que enlaza la documentación, y su archivo
  `.sha256` se puede comprobar también en Linux.
- Las pruebas ya no toman la configuración de correo de `instance/.env`.

### Seguridad
- `SECURITY.md` explica cómo avisar de una vulnerabilidad en privado.
- Conocer el email de una persona ya no alcanza para dejarla afuera del sistema: el bloqueo por
  intentos fallidos no se aplica a los navegadores que ya ingresaron a esa cuenta. Los intentos
  desde cualquier otro navegador siguen limitados por cuenta. No requiere migración.

### Informes y API
- El resumen de ventas suma en la base: con 60.000 ventas de prueba, un año pasa de 472 a 170 ms,
  con los mismos importes.
- La mejora del informe de un día se puede volver a medir con `devtools/medir_informe.py`. Los
  tiempos publicados (195 a 1 ms) salen de ese programa y reemplazan a los anteriores.

### Código
- El registro de ventas y de compras se divide en pasos y recibe sus datos agrupados. El
  comportamiento no cambia.
- Las consultas de los listados pasan de las rutas a los servicios.
- mypy revisa los tipos de ventas y stock, y ESLint el JavaScript. Son herramientas de desarrollo:
  el sistema no suma dependencias.

### Pantallas
- El menú agrupa las pantallas por tarea: vender, stock, resultados y administración.
- El carrito de Ventas, Pedidos y Compras muestra el subtotal de cada producto.
- «Desactivar» deja de competir con las demás acciones de Productos.
- Logo nuevo y superficies lisas, sin degradados. Un dato de correo que falta se muestra como «Sin
  configurar».
- El carrito de Ventas, Pedidos, Compras y Movimientos ya no obliga a desplazarse de costado:
  en columnas angostas cada producto ocupa una ficha, con el rótulo de cada dato.
- El selector de unidades y el costo de compra tienen el estilo de los demás campos, y los
  campos de una misma fila quedan alineados aunque solo uno tenga ayuda.
- **Inicio, Análisis e Informes**: las tarjetas de resumen llenan la fila en cualquier ancho y
  con cualquier rol, sin huecos.
- **Gráficos**: muestran el importe exacto con mouse, toque o teclado; la leyenda oculta y
  muestra series, y cada serie se distingue también por el trazo o el relleno. Inicio permite
  elegir 7, 30 o 90 días y dibuja también el período anterior.
- **Cortes de conexión**: un solo «Reintentar» recupera todo lo que falló en la pantalla, sin
  volver a pedir lo que sí cargó; antes cada bloque se recuperaba por separado. También repone
  las listas de categorías y proveedores, que quedaban vacías sin aviso. En Configuración los
  formularios esperan los datos guardados: ya no se pueden enviar vacíos después de un corte.
- **Contraste**: textos de ayuda, bordes de campos y foco alcanzan WCAG 2.2 AA.
- **Escritorio**: Ventas y Pedidos ponen el carrito y el cobro al lado del buscador; el total y
  el botón de confirmar quedan a la vista aunque haya muchos productos. Ventas suma una guía
  breve de uso, que deja su lugar a los resultados de la búsqueda.
- **Celular**: barra inferior con las pantallas permitidas para cada rol y «Más» para el menú
  completo, que se puede usar con teclado. Las tablas se muestran como fichas y los controles
  miden al menos 44 px. Los filtros se pliegan detrás de un botón que dice cuántos hay en uso y
  se abren solos si el servidor rechaza alguno.
- **Cobro en el celular**: con productos cargados, la cantidad, el total y el botón de confirmar
  quedan fijos sobre la barra de navegación en Ventas, Pedidos y Compras. Si falta un dato, el
  botón lleva hasta el campo.
- **Modo claro** opcional, con el botón del encabezado. El oscuro violeta sigue siendo el
  predeterminado; cada dispositivo recuerda el suyo. Los dos cumplen WCAG 2.2 AA.
- **Menú lateral** que se contrae en computadora: quedan los iconos, con su nombre al pasar el
  mouse o llegar con el teclado, y el contenido usa el lugar.
- Textos un punto más grandes, con una escala única en `tokens.css`, e iconos en los indicadores.
- **Logo de cada negocio**: se sube desde Configuración y encabeza el menú, junto al nombre. Se
  recodifica como las fotos de productos, se guarda en `instance/uploads/negocio` y cada cambio
  queda en la auditoría.
- El carrito de Ventas, Pedidos y Compras muestra la **foto** de cada producto, o un dibujo si no
  tiene.

### Instalación
- `flask stock migrar` e `instalar` comprueban antes de empezar que MySQL permita crear
  triggers. Con el registro binario activo (así viene MySQL 8) fallaban a mitad de camino y
  dejaban tablas creadas que impedían reintentar.

### Seguridad
- **Redirección abierta** al iniciar sesión: `?siguiente=/%09/otro-sitio` llevaba a otro sitio,
  porque el navegador descarta la tabulación. Se valida en el servidor y en el navegador.
- Una cuenta desactivada ya no se distingue por el tiempo de respuesta del login.
- El cambio de contraseña limita los intentos (10 cada 15 minutos por usuario).

### Integridad de operaciones y respaldos
- **Reintentos simultáneos**: si dos solicitudes con la misma clave se cruzan, la que pierde
  devuelve el resultado ya registrado (antes podía responder «sin stock» o un error 500 de una
  operación que sí se había hecho). Una conexión perdida al confirmar responde 503.
- Las pantallas conservan la clave hasta saber el resultado; al reintentar muestran la
  operación registrada, también si el carrito se editó después (`core/intenciones.js`).
- **Pedidos**: convertir muestra y exige el importe vigente (`total_esperado` obligatorio en
  la API); una cotización que ya no corresponde a los ítems deja de poder guardarse
  (`core/cotizador.js`). Nuevo `GET /pedidos/{id}/cotizacion`.
- Recalcular ya no usa una lista desactivada; convertir sin recalcular conserva la lista con
  la que se cotizó aunque el cliente haya recibido otra.
- Un pedido **reservado** se puede entregar aunque el producto, la variante o la presentación
  se hayan desactivado después. Los no reservados siguen bloqueados.
- **Bultos**: la presentación leída por código no se pierde si la lista de bultos tarda o falla.
- **Clientes**: `1500.50` se enviaba como `150050` en cobros y límite de crédito; editar un
  cliente con su lista desactivada se la quitaba sin aviso.
- **Respaldos**: se rechazan los que no traen todos los triggers o la versión del esquema.
  `flask stock verificar` suma `tablas`, `triggers` y `ultimo_respaldo`, y distingue
  `[SIN VERIFICAR]`; nuevo `flask stock verificar-respaldo ARCHIVO`.
- **Respaldos con GTID**: mysqldump se ejecuta con `--set-gtid-purged=OFF`. En un servidor con
  `gtid_mode=ON` el respaldo fallaba por falta de privilegios (error 1227) y, de hacerse con
  otra cuenta, no se podía restaurar en el mismo servidor (error 3546).

### Preparación de la entrega
- `flask stock verificar` agrega el chequeo **`permisos_app`**: compara los permisos del
  usuario de la aplicación, tabla por tabla, con `sql/grants_app.sql.template` y falla si
  falta alguno (por ejemplo, si no se volvió a ejecutar la plantilla después de la 0003).
- `flask stock instalar` hace la misma comparación y se detiene sin guardar nada si falta
  algún permiso (antes solo probaba las tablas de la instalación).
- `scripts/build_release.py` también se niega si la documentación entregada conserva un
  marcador de dato pendiente («a completar» entre corchetes).
- Documentación: apartado «Licencia» de `docs/ENTREGA.md`, verificación del SHA-256 por
  canal separado (`docs/ACTUALIZACION.md`) y orden de puesta en marcha en
  `devtools/README.md`.

### Correos, avisos e importación
- **Correos**: se informan y auditan los destinatarios rechazados (entrega parcial); se
  distingue fallo confirmado (se puede reintentar) de entrega incierta (nunca se repite
  sola); un error en el QUIT ya no convierte en fallo un correo aceptado.
- Con varios destinatarios el remitente recibía una copia, también del resumen con costos, y
  su aceptación ocultaba el rechazo de todos los demás. Ahora solo van a los configurados.
- **Resumen diario**: resultado guardado por correo y por persona; si falla una audiencia se
  reintenta solo esa. «Enviar ahora» ya no fuerza: pide confirmación si ya se había enviado.
- **Aviso de stock**: una vez por día aunque la tarea corra dos veces a la vez (`--forzar`
  para repetir). El límite de 500 se aplicaba antes de filtrar por proveedor y dejaba
  productos afuera sin avisar.
- **Importación**: la vista previa compara como la base (sin distinguir acentos ni
  mayúsculas) en nombres, categorías, SKU y códigos, y detecta los códigos de bultos.

### Límites, políticas y rendimiento
- Un importe de más de 28 dígitos o una fecha extrema (año 1 o 9999) en un filtro responde 422
  (antes, error 500).
- **Políticas comerciales** (Configuración): descuento máximo para quien no puede editar
  precios y liberación de reservas vencidas (`flask stock liberar-reservas`, tarea nueva). Sin
  configurarlas, todo funciona como antes. No requieren migración.
- **Bloqueos**: anular una venta o un cobro usa el mismo orden que vender y cobrar; antes las
  tres operaciones a la vez podían formar un deadlock (que se reintentaba).
- Un ajuste, conteo o anulación de compra que deja menos stock que lo reservado lo advierte.
- **Rendimiento**: el informe de ventas ya no agrupa toda la historia, un cobro solo trae y
  bloquea las ventas con deuda, y los listados de pedidos y cobros no consultan por fila.
- El listado de pedidos señala los vencidos. `docs/PERMISOS.md` corrige el alcance de Caja y
  documenta los descuentos.

### Operativa mayorista y panel de análisis (esquema 0003)
- **Migración 0003** (solo agrega): `clientes`, `listas_precios`, `precios_lista`,
  `presentaciones`, `pedidos`, `detalle_pedidos`, `cobros`, `imputaciones`; columnas
  opcionales en ventas (`cliente_id`, `lista_id`, medio `cuenta_corriente`) y en los detalles
  de ventas y compras (presentación, bultos, factor). Triggers de inmutabilidad, CHECK de
  coherencia, secuencias `pedido` y `cobro`, y `trg_ventas_bu` ampliado. La bajada se niega
  si ya hay datos mayoristas. **Después de migrar hay que volver a ejecutar
  `sql/grants_app.sql.template`** (permisos de las tablas nuevas).
- **Clientes** con CUIT validado, condición comercial, límite de crédito y lista de precios.
- **Listas de precios con escalas por cantidad**; el servidor calcula siempre el precio
  (`POST /ventas/cotizar`); elegir una lista a mano requiere `precios.editar`.
- **Presentaciones (bultos)** con factor entero exacto, también en compras; el buscador
  encuentra el código de barras de un bulto y lo carga directo.
- **Pedidos y presupuestos** con reserva de stock (sin movimientos), vencimiento,
  conversión en venta (precios cotizados o actuales) y cancelación.
- **Cuenta corriente**: ventas a crédito (`ventas.credito`, límite de crédito), cobros con
  imputación automática o manual, anulación de cobros y estado de cuenta.
- **Permisos nuevos**: `clientes.ver/editar`, `precios.editar`, `pedidos.ver/registrar`,
  `ventas.credito`, `cuentas.ver`, `cobros.registrar/anular` (ver `docs/PERMISOS.md`).
- **Panel de Análisis**: evolución de ventas por día/semana/mes contra el período anterior,
  ventas vs. costo y margen (solo con costos), participación por categoría y medio de pago,
  más vendidos, baja rotación, inventario por categoría y stock crítico.
- Pantallas nuevas: Clientes, Pedidos, Listas de precios y Análisis; Ventas, Compras y
  Productos ganan cliente, presentaciones y precio cotizado por el servidor.
- `stock_insuficiente` informa además `stock` y `reservado`.

### Bloque final — pantallas, roles, anulación de compras y entrega
- **Roles nuevos** (migración `0002`, solo amplía el ENUM `usuarios.rol`): **Caja**
  (vende y consulta ventas), **Depósito** (compras sin históricos de costos, ajustes,
  conteos y movimientos) y **Auditor** (solo lectura, nunca costos ni márgenes: en la
  auditoría los costos aparecen como "[oculto: …]"). Siguen las reglas existentes:
  siempre un administrador activo y cierre de sesiones al cambiar el rol. La migración
  no baja si algún usuario tiene un rol nuevo.
- **Anulación de compras** (`POST /compras/{id}/anular`, permiso `compras.anular`):
  devoluciones compensatorias `devolucion_proveedor` con referencia a la compra; todo o
  nada, `409 stock_insuficiente` con el detalle si parte ya se vendió o ajustó.
- **Datos del negocio y moneda** editables (`/configuracion/negocio`, `/configuracion/moneda`)
  con auditoría antes/después; la moneda solo cambia la presentación.
- **Filtros**: auditoría por `entidad` + `entidad_id`; ventas y compras por últimas
  `semanas`; compras por `estado`.
- **Pantallas nuevas**: Compras (registro con costos, historial, detalle y anulación),
  Proveedores, Categorías, Usuarios (alta, rol, activación, restablecer contraseña),
  Importación (plantilla, revisión por fila, confirmar o descartar) y Mi cuenta (cambio
  de contraseña). Productos: edición de datos, variantes (precios, mínimo, activo),
  nuevas variantes e imagen. Configuración: negocio y moneda. Menú por rol y rol visible
  en el encabezado. Formulario en diálogo reutilizable (`core/dialogo.js`) y subida de
  archivos con CSRF (`subir` en `core/api.js`).
- **Entrega**: `devtools/README.md` explica cómo armar el paquete con
  `scripts/build_release.py` una vez completada `LICENSE` (verificado sobre una copia con
  una licencia de prueba: 157 archivos, sin `instance/`, tests ni herramientas).

### Importes y restauración
- **Importes en el servidor**: el campo `Dinero` acepta como texto solo dígitos ASCII
  con punto o coma decimal, igual que el navegador. Se rechazan la notación científica
  (`1e3`), `+5`, `1_000`, `.5`, separadores de miles, `Infinity`/`NaN` y dígitos de otros
  alfabetos, con el mensaje "Importe inválido". Aplica a precios, costos de compra,
  descuentos, totales esperados e importación de planillas.
- **Aviso de importe máximo en pantalla** (999.999.999.999,99, el mismo tope del
  servidor): en Ventas, si el subtotal lo supera se muestra el aviso y no se puede
  confirmar; el descuento y los precios del alta de productos se validan al escribir y
  no se envían si son inválidos o superan el máximo. Un test comprueba que el tope del
  navegador y el del servidor sean el mismo.
- **`docs/BACKUPS.md`**: orden de restauración (crear los usuarios de MySQL antes, cargar
  como administrador), por qué importa el DEFINER de los triggers (errores 1227 y 1449),
  cómo verificarlo y qué hacer si cambió el host. La carga en Windows usa `cmd /c` con `<`
  en lugar de `Get-Content | mysql`, que puede alterar tildes y eñes en PowerShell 5.1.

### Gmail y cierre autónomo
- **Gmail / Google Workspace**: detección automática (`smtp.gmail.com`, relay de
  Workspace o cuenta `@gmail.com`) y guía en `.env.example` (contraseña de aplicación con
  verificación en 2 pasos, alias "Enviar correo como", restricciones de Workspace, sin
  OAuth2). La contraseña de aplicación se limpia de espacios al leerla (también los no
  separables de copiar y pegar); nunca se muestra ni se registra.
- **Advertencias de configuración** al arrancar, en `flask stock probar-correo` y en
  Configuración: remitente distinto de la cuenta de Gmail, contraseña que no parece de
  aplicación, falta de usuario, puerto y seguridad incompatibles, remitente de otro dominio.
- **Modo seguro**: fuera de producción `MAIL_MODO=smtp` pasa a `archivo` salvo
  `MAIL_PERMITIR_ENVIO_REAL=1`, y el envío SMTP lo vuelve a comprobar justo antes de
  conectarse (`envio_real_bloqueado`).
- **Errores claros** por causa (`credenciales_invalidas`, `requiere_password_aplicacion`,
  `limite_envios`, `sin_conexion_smtp`, `error_tls`, `remitente_rechazado`,
  `destinatario_rechazado`), sin repetir el texto del servidor.
- **Probar el correo**: `flask stock probar-correo --para <email>` y botón "Enviar prueba"
  en Configuración (pide confirmación si el envío es real; queda en la auditoría).
- **Resumen diario de ventas** (`services/resumen_diario.py`, `flask stock resumen-diario`,
  sección en Configuración): solo a usuarios activos; quien ve costos recibe costo y margen
  en un correo aparte; una vez por día (`--forzar` para reenviar); sin cambios de esquema.
- **Tareas programadas y servicio** (`tareas/`): `registrar_tareas.ps1` (Programador de
  tareas de Windows, con `-Simular`, `-Quitar` e `-IncluirServidor`), `ejecutar.ps1`,
  `ejecutar.sh`, `crontab.ejemplo` y unidad de systemd endurecida. Registro en
  `instance/logs/tareas.log`.
- Documentación nueva: `docs/SERVICIO.md` y `docs/ENTREGA.md`; actualizadas
  `INSTALACION.md`, `BACKUPS.md`, `API.md` y `README.md`. `tareas/` entra en el paquete.
- `flask stock avisar-stock` informa los errores de correo sin traza técnica.

### Renderizado
- **Cancelación de consultas viejas** (`AbortController`): al tipear rápido o cambiar un
  filtro, la consulta anterior se cancela; una respuesta tardía nunca pisa a la nueva.
  `api()` acepta `signal` y la cancelación no se muestra como error.
- **Estados uniformes** (`core/carga.js`): "Cargando…" en la primera carga o si la
  respuesta tarda más de 250 ms; mientras tanto el contenido anterior queda atenuado, sin
  parpadeo. Errores en la misma zona con botón "Reintentar". Aplicado a Inicio, Productos,
  Ventas, Movimientos, Informes, Auditoría y al buscador.
- **Espera al tipear** en todos los filtros de texto (300 ms; Enter consulta ya). En
  Ventas el filtro de cliente ya no espera a salir del campo.
- **Actualizaciones parciales**: agregar o quitar productos del carrito o de un movimiento
  toca solo esa fila; anular una venta actualiza solo su fila. Informes carga sus bloques
  en paralelo y cambiar el formato de exportación ya no vuelve a consultar.
- **Categorías en caché** por sesión (5 minutos, `sessionStorage`), borrada al iniciar o
  cerrar sesión.
- **Estáticos versionados** con caché larga (`/static/v/<version>/...`, un año,
  `immutable`): la versión sale del contenido y cambia sola al actualizar.
- Cantidades de movimientos siempre enteras en pantalla (como en Ventas).
- Tests: rutas versionadas, caché y rutas inválidas (Python); espera al tipear,
  cancelación y caché (JavaScript con Node).

### Búsqueda rápida
- Nuevo `GET /api/v1/variantes?q=&con_stock=&limite=` (`services/busqueda.py`): devuelve
  cada variante con el nombre de su producto en **una sola consulta**. El buscador de
  Ventas y Movimientos (`core/selector.js`) hace ahora 1 petición en lugar de 1 + N
  (antes pedía el detalle de cada producto encontrado, uno por uno).
- La búsqueda usa solo índices: código de barras exacto, prefijo de SKU y el índice
  FULLTEXT ya existente sobre nombre y descripción (palabras en cualquier orden, por
  prefijo, sin importar tildes). Se eliminó `LIKE '%texto%'` del listado de productos.
- El listado de productos con `q` calcula stock y precios solo de los productos
  encontrados, no de todo el catálogo.
- Medido con 20.000 productos y 35.000 variantes: buscador de 130–305 ms a 3–28 ms;
  listado con búsqueda de 130–295 ms a 6–92 ms. `EXPLAIN` confirma uso de
  `ft_productos_nombre_descripcion`, `uq_variantes_sku` y claves primarias.
- Cambio de comportamiento: un fragmento del medio de una palabra ya no coincide
  (`mera` no encuentra "Remera"); a cambio, las palabras se encuentran en cualquier orden
  ("remera azul" encuentra "Remera de algodón azul") y también en la descripción.
- Sin migraciones: el índice FULLTEXT ya existía desde la migración 0001.

### Precisión y redondeo comercial
- Nuevo módulo único `app/precision.py`: todo redondeo pasa por ahí, con **redondeo
  comercial `ROUND_HALF_UP`** (0,125 → 0,13; 12,25 % → 12,3 %) en lugar del bancario por
  defecto de Python. Precisión intermedia de 40 dígitos; solo se redondea al final.
  Un test impide que vuelva a aparecer un `quantize` fuera del módulo.
- Afecta solo a porcentajes de margen, variaciones y promedios (ticket promedio). Los
  importes de línea y totales no cambian: precio × cantidad entera ya era exacto.
- **Importes máximos**: una línea o un total por encima de 999.999.999.999,99 (tope de las
  columnas `DECIMAL(14,2)`) ahora es un 422 `importe_excedido` claro, en ventas y compras,
  en lugar de un error de la base (500). El error 1264 de MySQL también se traduce a 422.
- Navegador: nuevo `static/js/core/decimal.js` con **centavos enteros (`BigInt`)**
  calculados desde el texto (sin punto flotante) para el total estimado de ventas, el
  descuento (con validación en pantalla) y los precios del alta de productos (acepta
  "1.500,50"). Los importes se formatean desde texto exacto. Cantidades siempre enteras.
- Tests de casos borde: unitarios (,005; ,125; 2,675; negativos; máximos; 200 líneas),
  JavaScript con Node (`tests/js`, se omiten si Node no está instalado) y MySQL real
  (margen 12,3 %, ticket promedio 10,01, 30 líneas exactas, tope en ventas y compras).

### Paquete integral — avisos, auditoría, entrega e interfaz
- **Correo por instalación** (`services/correo.py`): `MAIL_MODO` = `desactivado` | `archivo`
  (guarda .eml en `instance/correos`, nunca envía; por defecto fuera de producción) |
  `smtp` (STARTTLS/SSL). Credenciales solo en `instance/.env`; la contraseña nunca se
  devuelve ni se registra. Validación de configuración al arrancar.
- **Avisos** (`services/avisos.py`): resumen de stock bajo/agotado para destinatarios
  configurados en el sistema y pedido de reposición al email del proveedor; plantillas
  texto + HTML (escapadas), vista previa, envío auditado, sin costos. Varios destinatarios
  van en copia oculta. Comando programable `flask stock avisar-stock`.
- **Auditoría** consultable (`GET /auditoria`, permiso `auditoria.ver`) con filtro por las
  últimas N semanas, acción, entidad y usuario; `semanas=N` también en movimientos.
- **Retención configurable** por instalación (claves de idempotencia, correos guardados,
  logs) con `flask stock depurar [--simular]`. Movimientos, ventas, compras y auditoría
  nunca se borran (integridad).
- **Respaldo** `flask stock backup` (mysqldump con el usuario de respaldos, credenciales en
  archivo temporal, verificación de tablas y "Dump completed").
- **Entrega**: `scripts/build_release.py` (lista blanca, escáner de datos sensibles,
  licencia definida, tests, zip + SHA-256). Documentación `docs/BACKUPS.md` y
  `docs/ACTUALIZACION.md`; `INSTALACION.md` y `.env.example` con correo y respaldos.
- **Interfaz del panel**: menú lateral por rol (escritorio) y menú desplegable accesible
  en celular (teclado, Escape, foco), enlace "Saltar al contenido", `prefers-reduced-motion`.
  Pantallas: Inicio (indicadores, gráfico, alertas, más vendidos, últimos movimientos),
  Productos (filtros, detalle, alta con variantes, activar/desactivar), Ventas (buscador por
  nombre/SKU/código, carrito, total estimado con verificación del servidor, anulación con
  motivo), Movimientos (registro por tipo según permiso, historial por semanas), Informes
  (indicadores, más vendidos, valor del inventario, exportación), Auditoría y Configuración
  (estado del correo, avisos con vista previa, retención). Sin JS ni estilos inline (CSP).

### Importación y exportación
- **Importación de productos** (Excel .xlsx o CSV) en dos pasos: vista previa sin escribir
  nada (encabezados, tipos, formatos, duplicados en el archivo y contra la base, errores
  por número de fila) y confirmación con el **mismo archivo** (huella SHA-256), revalidado
  contra el estado actual. Todo o nada por defecto; `omitir_filas_con_error` opcional.
- La importación **solo crea productos nuevos**: SKU, código de barras o nombre existentes
  se informan como error, nunca se modifican. Filas con el mismo nombre = variantes.
  Stock inicial como movimiento con referencia a la importación. Un archivo ya importado
  no se reimporta. Categorías inexistentes: error, o se crean con `crear_categorias`.
- Seguridad de archivos: fórmulas de Excel nunca evaluadas, XML protegido (defusedxml),
  límite de descompresión (zip bomb), máximo 5000 filas, columnas sin encabezado rechazadas.
- Plantilla descargable (.xlsx con hoja de instrucciones, o .csv) e historial.
- **Exportación** de inventario, movimientos, ventas, más vendidos, valor del inventario y
  catálogo a Excel y CSV, con los mismos filtros que los listados (filtros compartidos en
  código). Costos solo con `productos.ver_costos`; cada exportación queda auditada.
- **Protección contra inyección de fórmulas**: textos que empiezan con `= + - @`,
  tabulador o retorno de carro (y variantes de ancho completo) se anteponen con `'`; en
  Excel además se guardan como texto. CSV en UTF-8 con BOM y separador `,` o `;`.
- Nuevas dependencias: openpyxl y defusedxml (fijadas con hash).

### Dashboard, alertas e informes
- `GET /dashboard`: indicadores de stock, resumen de ventas del período con variación
  contra el período anterior y serie diaria continua, top 5 más vendidos y alertas.
  Valor del inventario y márgenes solo con `productos.ver_costos`; últimos movimientos
  solo con `movimientos.ver`.
- `GET /alertas`: agotados (stock 0) y stock bajo (0 < stock ≤ mínimo), con reposición
  sugerida (hasta 2 × mínimo) y proveedores asociados.
- Informes (`informes.ver`): inventario con totales, entradas/salidas por tipo y por
  variante, ventas (agrupadas por día, mes, medio de pago o usuario; anuladas aparte),
  más vendidos (por unidades o importe) y valor del inventario por categoría, también
  reconstruido a una fecha pasada desde el libro de movimientos.
- Filtros por período y categoría; agrupamiento en la zona horaria del negocio (una venta
  a las 23:30 locales no se cuenta en el día siguiente).
- Verificado en MySQL real con un escenario armado por la API: cada informe coincide con
  valores calculados a mano y con consultas independientes sobre las tablas.

### Ventas, compras y proveedores
- **Ventas** con varios ítems: precios vigentes y totales calculados en el servidor (el
  cliente no puede enviar precios ni totales); descuento ≤ subtotal; `total_esperado`
  opcional que detecta cambios de precio (409 `total_cambio`). Stock insuficiente → 409
  con detalle por ítem, sin registrar nada. Productos o variantes desactivados no se venden.
- **Numeración sin huecos** (`services/numeracion.py`): el número se toma al final de la
  transacción; si la venta falla no se consume. Verificado con 6 ventas simultáneas.
- Cada venta descuenta stock con movimientos `salida_venta` referenciados y guarda el
  costo de cada ítem al momento de la venta (márgenes visibles solo con
  `productos.ver_costos`). Idempotencia con UUID, guardado también en la venta.
- **Anulación** (`ventas.anular`): motivo obligatorio, movimientos compensatorios
  `anulacion_venta`, estado `anulada`; nada se borra y no se puede anular dos veces.
- **Proveedores**: alta, edición y activación; CUIT opcional con dígito verificador y único;
  productos asociados (manual y automáticamente al comprar).
- **Compras** (`compras.registrar`, incluye al empleado): entradas `entrada_compra`
  referenciadas, total del servidor, comprobante único por proveedor, actualización
  opcional de costos (solo admin, auditada). El empleado registra sin ver importes.
- Nuevo permiso `compras.ver` (solo admin) para consultar compras y sus costos.
- Compras: la anulación queda fuera de la v1; para revertir mercadería se usa un
  movimiento `devolucion_proveedor`.

### Movimientos de stock
- `services/stock.py` ampliado: **lotes** de movimientos manuales "todo o nada" (hasta 200
  ítems), bloqueo de variantes en orden ascendente de id (sin deadlocks entre lotes), y
  **conteo físico** que genera el ajuste por la diferencia (o ninguno si coincide).
- Tipos manuales con permiso propio: `entrada_compra` (`compras.registrar`, incluye al
  empleado); ajustes, pérdidas, dañados y devoluciones (`stock.ajustar`, solo admin).
  `stock_inicial`, `salida_venta` y `anulacion_venta` no se cargan a mano.
- Motivo obligatorio (3–255 caracteres), usuario responsable en cada movimiento,
  auditoría por operación; stock insuficiente → 409 con el detalle por ítem y sin aplicar
  nada; variante desactivada → solo salidas.
- Historial `GET /movimientos` paginado con filtros por tipo (varios), producto, variante,
  usuario, texto (SKU, producto, motivo) y rango de fechas en la zona horaria del negocio.
- `GET /stock/conciliacion` para el administrador (nuevo permiso `movimientos.ver`).
- **Corregido:** la conciliación devolvía `stock_calculado` como texto (DECIMAL de `SUM`);
  ahora es entero.
- Verificado en MySQL real: lotes concurrentes con orden inverso terminan ambos sin
  deadlock; tres salidas simultáneas sobre 3 unidades → una pasa, dos se rechazan, stock
  final 1; una manipulación directa de la base (saltando triggers) es detectada.

### Productos, variantes, categorías e imágenes
- Categorías: alta, edición, activación; nombre único sin distinguir mayúsculas; conteo de
  productos activos por categoría.
- Productos con una o varias variantes (atributos libres normalizados, combinación única
  por producto). SKU y código de barras únicos en todo el sistema: duplicado → **422** en
  el campo exacto (`variantes.N.sku`). Importes exactos con 2 decimales (`Dinero`).
- **Stock inicial como movimiento** `stock_inicial` a través del nuevo servicio único
  `services/stock.py` (bloqueo `FOR UPDATE`); `stock_actual` no es editable por la API.
- Listado paginado con búsqueda por nombre, prefijo de SKU o código de barras exacto
  (comodines de LIKE escapados), filtros por categoría, estado (`agotado`/`bajo`) y activos,
  orden por nombre/fecha/stock. Desactivar nunca borra: el historial se conserva.
- Imágenes: solo JPEG/PNG/WEBP verificados por contenido, re-codificados a WEBP (sin
  EXIF/GPS, sin contenido incrustado), límite de tamaño y de píxeles, máximo 1600 px;
  guardadas en `instance/uploads/` con nombre aleatorio y servidas solo con sesión
  (`/api/v1/archivos/...`, sin acceso a rutas fuera de la carpeta).
- El empleado no recibe `precio_compra`, `margen` ni `margen_porcentaje` en ninguna respuesta.
- Auditoría de altas y cambios de catálogo con estado anterior (incluidos precios).
- **Corregido:** las columnas JSON opcionales guardaban `None` como el valor JSON `null`
  en lugar de `NULL`; el `CHECK` de `variantes.atributos` lo detectó. Ahora se usa
  `JSON(none_as_null=True)` (sin cambios de esquema).
- **Robustez:** si la imagen reemplazada está en uso (Windows), no se interrumpe la
  operación; el archivo viejo queda sin referencia y se informa en el log.
- Nueva dependencia: Pillow (fijada con hash en `requirements.lock`).

### Autenticación y permisos
- Login/logout por sesión (Flask-Login) con CSRF real, Argon2id y rehash automático.
- **Acceso denegado por defecto:** toda ruta de `/api` exige sesión salvo `health` y
  `auth/login`; toda página exige sesión salvo el login (un test recorre todas las rutas).
- Roles `admin`/`empleado` con matriz de permisos (`security/permisos.py`,
  `docs/PERMISOS.md`, sincronizados por test) y decorador `@requiere_permiso`.
- Mensaje de error de login idéntico exista o no la cuenta, con tiempo de respuesta
  similar; límite por IP y por email (uniforme) y bloqueo temporal persistente tras 5
  fallos (`LOGIN_MAX_INTENTOS`, `LOGIN_BLOQUEO_MINUTOS`).
- Revocación real de sesiones con `version_sesion`: logout (todos los dispositivos),
  cambio/restablecimiento de contraseña, cambio de rol y desactivación invalidan cookies
  existentes, incluidas copias. Vencimiento por inactividad y máximo absoluto
  (`SESSION_MAX_HORAS`).
- API de usuarios para administradores: listado paginado/filtrado, alta, edición,
  activación/desactivación y restablecimiento de contraseña (idempotentes; la contraseña
  se excluye del hash de idempotencia). Un admin no puede degradarse; siempre queda un
  administrador activo. Validación con Marshmallow que rechaza campos desconocidos.
- Primera pantalla: login con el diseño del producto (tokens CSS, JS en módulos, sin
  estilos ni scripts inline; validación en el cliente y en el servidor, redirección
  segura con `siguiente`). Cliente `static/js/core/api.js` con CSRF e idempotencia.

### Núcleo backend y API
- `services/transacciones.py`: transacción con commit/rollback y **reintento automático**
  ante deadlock (1213) y lock wait timeout (1205), con backoff y jitter. Traducción de
  errores de MySQL a errores de dominio (SIGNAL de triggers → 409 con código; CHECK → 422;
  duplicado → 409 sin exponer el valor; FK, largo y formato → 422).
- `services/idempotencia.py` + decorador `@idempotente`: header `Idempotency-Key`,
  `hash_payload` SHA-256 de JSON canónico; repetición → misma respuesta con
  `Idempotent-Replayed: true`; otra carga útil, usuario o endpoint → 409; pedidos
  simultáneos con la misma clave no duplican.
- `services/auditoria.py`: auditoría en la misma transacción, con enmascarado de
  contraseñas/hashes/tokens, IP, user-agent y `request_id`.
- Convención de API (`api/respuestas.py`, `docs/API.md`): `{"data"}`/`{"data","meta"}`,
  paginación validada (máx. 100), orden por lista blanca, fechas ISO-8601 UTC y decimales
  como texto exacto (`json_provider.py`).
- `flask stock instalar`: instalación limpia e interactiva (negocio, moneda ARS por
  defecto, CUIT con dígito verificador, primer admin con Argon2id y política de 12+
  caracteres). Atómica; se niega si ya está instalado; sin datos de ejemplo.
- `flask stock verificar`: conexión, versión de esquema, instalación, conciliación de stock
  y detección de privilegios excesivos del usuario de la aplicación.
- **Decisión:** la prueba de permisos previa a instalar usa `INSERT … SELECT … WHERE 1 = 0`
  (valida el privilegio sin insertar filas), para no consumir `AUTO_INCREMENT`: el primer
  administrador de una instalación limpia queda con `id = 1`.

### Esqueleto
- Fábrica de la aplicación, configuración solo por entorno (`instance/.env`).
- Bloqueo de arranque inseguro en producción (DEBUG, SECRET_KEY débil, usuario root).
- Errores JSON uniformes con `request_id`; headers de seguridad (CSP estricta, noindex).
- Logging rotativo en `instance/logs/` con redacción de secretos.
- `GET /api/v1/health`; CLI `flask stock verificar-config`.
- Lista blanca de entrega y escáner de datos sensibles (`scripts/release_check.py`).

### Base de datos
- Migración `0001`: 16 tablas con FK (RESTRICT), índices, FULLTEXT y CHECK.
- Triggers: historial inmutable; ventas/compras solo anulables; el stock solo cambia
  insertando un movimiento (`stock_actual = Σ movimientos` garantizado por la base).
- `sql/grants.sql.template` y `sql/grants_app.sql.template` (mínimo privilegio).
- CLI: `flask stock migrar`, `estado-migracion`, `sql-migracion`.
- Consultas de conciliación (`app/services/conciliacion.py`).

### Verificación contra MySQL 8.4.9 real
- La migración `0001` se aplicó sin cambios: los 32 `CHECK` (incluido el `REGEXP` del
  CUIT), las 19 FK y los 16 triggers funcionan tal como se diseñaron. No fue necesario
  ajustar ninguna restricción ni trigger.
- **Corregido (modelo):** el valor por defecto de `ventas.descuento` se declara como
  `0.00` (constante `CERO_MONEY`), que es como MySQL lo informa para `DECIMAL(14,2)`.
  Antes, `alembic check` detectaba una diferencia falsa que habría generado una
  migración innecesaria. El esquema en la base no cambia y la migración `0001` no se toca.
- Permisos de `stock_app` verificados con `SHOW GRANTS`: idénticos a
  `sql/grants_app.sql.template`. Intentos de `DELETE`/`UPDATE`/`TRUNCATE`/`DROP`/`ALTER`
  sobre el historial y de leer `mysql.user` son rechazados (error 1142).
- Tests de `tests/mysql/` más estrictos: ahora verifican el código de error y el nombre de
  la restricción violada (no solo que "hubo un error"). Nuevos tests: validación del CUIT
  por `REGEXP` y **salidas concurrentes** sobre la misma variante (la base rechaza la
  segunda y el stock no se pisa).
- Notas de MySQL 8.4 documentadas: con binlog activo hace falta
  `log_bin_trust_function_creators=1` para que `stock_migrator` cree triggers; un valor
  más largo que la columna (p. ej. un CUIT con guiones) se rechaza por modo estricto
  (error 1406) antes de evaluar el `CHECK`.

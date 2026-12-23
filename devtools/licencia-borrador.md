# BORRADOR de licencia comercial: sin validez

Lista de decisiones para redactar la licencia que recibe un negocio. **No es una licencia, no otorga derechos y no se
entrega con el sistema.** Las opciones son puntos de partida, no recomendaciones legales: el
texto definitivo lo decide el titular y conviene que lo revise un profesional del derecho.

Hoy `LICENSE` solo permite leer el código para evaluarlo. `scripts/build_release.py` se niega a
armar el paquete mientras no tenga la línea `Tipo de licencia: comercial`.

## Datos que faltan

- Nombre completo o razón social del titular, y CUIT.
- Domicilio legal y un medio de contacto para licencias.
- Ley aplicable y jurisdicción.

## Decisiones

| Tema | Qué hay que definir |
|---|---|
| Alcance | ¿Quién puede usarlo y para qué? ¿Solo el negocio comprador? |
| Instalaciones | ¿Cuántos equipos, sucursales y bases por licencia? |
| Plazo y precio | ¿Pago único o abono? ¿Qué pasa al vencer o si se deja de pagar? |
| Código fuente | El paquete lo incluye. ¿El comprador puede modificarlo? ¿Con qué límites? |
| Cesión y reventa | ¿Se puede transferir, sublicenciar o revender? |
| Soporte | ¿Está incluido? ¿Por cuánto tiempo, por qué medio y con qué plazo de respuesta? |
| Actualizaciones | ¿Están incluidas? ¿Hasta qué versión o fecha? |
| Garantía y responsabilidad | ¿Qué se garantiza y hasta qué monto se responde? |
| Datos y respaldos | Son del negocio y quedan en su equipo (`docs/ENTREGA.md`). ¿Se deja por escrito? |
| Finalización | ¿Cuándo termina la licencia y qué debe hacer el comprador? |

Los componentes de terceros (`requirements.lock`) conservan sus propias licencias: hay que
revisarlas y mencionarlas.

## Al terminar

1. En la copia que se entrega, reemplazá `LICENSE` por el texto definitivo, con la línea
   `Tipo de licencia: comercial`, y quitá del `README.md` la nota de proyecto de referencia.
2. Actualizá `VERSION` y el apartado «Sin publicar» de `CHANGELOG.md`.
3. Corré `scripts/build_release.py` (ver `devtools/README.md`).

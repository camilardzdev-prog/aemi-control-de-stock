# devtools/ — SOLO desarrollo

Esta carpeta **no se entrega** al comprador (está fuera de `scripts/release_manifest.txt`).

## Armar el paquete de entrega (lo hace el titular, no el comprador)

1. Completá `LICENSE` con el texto legal definitivo: mientras diga "PENDIENTE", el
   empaquetado se niega.
2. Completá el apartado "Licencia" de `docs/ENTREGA.md` (tiene un marcador).
3. Desde la raíz del proyecto:
   ```powershell
   .\.venv\Scripts\python.exe scripts\build_release.py
   ```
   Corre el control de entrega (lista blanca y búsqueda de datos sensibles) y la batería
   de tests, y genera `dist\aemicode-stock-<versión>.zip` con su `.sha256`.
4. Entregá el zip y el valor SHA-256 por canales separados: así el comprador puede
   comprobar la integridad antes de instalar.

Contendrá, a partir de la Etapa 3:

- `seed_demo.py`: carga de datos ficticios para demos. Se niega a ejecutarse si
  `APP_ENV` no es `development` y exige `--confirmar`.
- `fixtures/`: archivos de ejemplo para pruebas de importación.

Disponible desde la verificación de la Etapa 2:

- `cuenta_tests.sql.template`: cuenta MySQL `stock_test`, limitada a las bases
  `aemicode_stock_test_%`, para ejecutar `tests/mysql/`.

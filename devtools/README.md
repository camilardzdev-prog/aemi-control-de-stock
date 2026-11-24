# devtools/ — SOLO desarrollo

Esta carpeta **no se entrega** al comprador (está fuera de `scripts/release_manifest.txt`).

Contendrá, a partir de la Etapa 3:

- `seed_demo.py`: carga de datos ficticios para demos. Se niega a ejecutarse si
  `APP_ENV` no es `development` y exige `--confirmar`.
- `fixtures/`: archivos de ejemplo para pruebas de importación.

Disponible desde la verificación de la Etapa 2:

- `cuenta_tests.sql.template`: cuenta MySQL `stock_test`, limitada a las bases
  `aemicode_stock_test_%`, para ejecutar `tests/mysql/`.

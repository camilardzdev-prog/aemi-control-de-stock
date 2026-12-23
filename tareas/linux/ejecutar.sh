#!/usr/bin/env bash
# Ejecuta una tarea de mantenimiento de Aemi Control de Stock y deja constancia en instance/logs.
#
#   tareas/linux/ejecutar.sh backup | avisar-stock | resumen-diario | liberar-reservas | depurar | verificar
#
# Lo usan las líneas de tareas/linux/crontab.ejemplo. La configuración (y las contraseñas)
# se leen de instance/.env: este script no recibe ni muestra secretos.
# Devuelve el código de salida del comando (0 = correcto).
set -euo pipefail

comando="${1:-}"
case "$comando" in
  backup|avisar-stock|resumen-diario|liberar-reservas|depurar|verificar) ;;
  *) echo "Uso: $0 backup|avisar-stock|resumen-diario|liberar-reservas|depurar|verificar" >&2; exit 2 ;;
esac

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
flask="$raiz/.venv/bin/flask"
logs="$raiz/instance/logs"
log="$logs/tareas.log"

if [[ ! -x "$flask" ]]; then
  echo "No se encontró el entorno de Python en $raiz/.venv (ver docs/INSTALACION.md)." >&2
  exit 2
fi
mkdir -p "$logs"
cd "$raiz"
export PYTHONIOENCODING=utf-8

marca() { date '+%Y-%m-%d %H:%M:%S'; }
echo "[$(marca)] inicio: $comando" >> "$log"
set +e
"$flask" stock "$comando" >> "$log" 2>&1
codigo=$?
set -e
echo "[$(marca)] fin: $comando (código $codigo)" >> "$log"
exit "$codigo"

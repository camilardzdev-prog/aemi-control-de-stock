"""Arma el paquete de entrega para un comprador.

Uso:  python scripts/build_release.py [--saltear-tests]

1. Controla la selección (lista blanca) y busca datos sensibles (scripts/release_check.py).
2. Exige que LICENSE sea la licencia comercial: tiene que decir "Tipo de licencia: comercial".
3. Corre la batería de tests (salvo --saltear-tests).
4. Genera dist/aemicode-stock-<versión>.zip con solo los archivos de la lista blanca,
   más un SHA-256 del paquete para verificar su integridad al entregarlo.

Nunca incluye instance/ (configuración, secretos, imágenes, respaldos y logs del negocio),
tests/, devtools/ ni scripts/.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import release_check  # noqa: E402

LICENCIA_COMERCIAL = "Tipo de licencia: comercial"


def problema_de_licencia(texto: str) -> str | None:
    """El código publicado lleva una licencia de solo lectura: con esa no se entrega nada."""
    if LICENCIA_COMERCIAL in texto.splitlines():
        return None
    return f"LICENSE: falta la licencia comercial (una línea que diga «{LICENCIA_COMERCIAL}»)."


def main() -> int:
    saltear_tests = "--saltear-tests" in sys.argv
    archivos = release_check.archivos_de_entrega()
    problemas = release_check.problemas_de_seleccion(archivos) + [
        str(h) for h in release_check.escanear(archivos)
    ]
    if problema := problema_de_licencia((RAIZ / "LICENSE").read_text(encoding="utf-8")):
        problemas.append(problema)
    for relativo in archivos:  # documentación con marcadores sin completar
        if (
            relativo.endswith(".md")
            and "[a completar" in (RAIZ / relativo).read_text(encoding="utf-8").lower()
        ):
            problemas.append(f"{relativo}: tiene un marcador «[a completar…]» sin resolver.")
    if problemas:
        print("No se genera el paquete:")
        for p in problemas:
            print("  -", p)
        return 1

    if not saltear_tests:
        resultado = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=RAIZ
        )  # noqa: S603
        if resultado.returncode != 0:
            print("No se genera el paquete: hay tests que fallan.")
            return 1

    version = (RAIZ / "VERSION").read_text(encoding="utf-8").strip()
    destino = RAIZ / "dist" / f"aemicode-stock-{version}.zip"
    destino.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as paquete:
        for relativo in archivos:
            paquete.write(RAIZ / relativo, f"aemicode-stock-{version}/{relativo}")
    resumen = hashlib.sha256(destino.read_bytes()).hexdigest()
    (destino.with_suffix(".zip.sha256")).write_text(
        f"{resumen}  {destino.name}\n", encoding="utf-8", newline="\n"
    )
    print(f"Paquete: {destino} ({len(archivos)} archivos)")
    print(f"SHA-256: {resumen}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

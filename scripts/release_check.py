"""Controles de entrega: qué archivos se empaquetan y que no contengan datos sensibles.

Uso:  python scripts/release_check.py
Sale con código 1 si encuentra problemas. Lo usa build_release.py (Etapa 12) y los tests.
"""

from __future__ import annotations

import fnmatch
import re
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MANIFIESTO = RAIZ / "scripts" / "release_manifest.txt"

# Prefijos que JAMÁS pueden entrar en un paquete de entrega.
PROHIBIDOS = ("instance/", "tests/", "devtools/", "scripts/", ".venv/", "venv/", ".git/")
EXTENSIONES_PROHIBIDAS = (".env", ".sql", ".dump", ".sqlite", ".sqlite3", ".log", ".zip", ".pyc")

# Dominios reservados para documentación (RFC 2606) y textos genéricos permitidos.
EMAILS_PERMITIDOS = re.compile(r"@(example\.(com|org|net)|ejemplo\.(com|ar)|localhost)$", re.I)

REGLAS = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    (
        "ruta_personal",
        re.compile(r"(?i)[A-Z]:\\+Users\\+|/home/[a-z_][a-z0-9_-]*/|/Users/[A-Za-z]"),
    ),
    (
        "credencial_literal",
        re.compile(
            r"(?i)\b(password|passwd|secret_key|api_key|token)\b\s*[=:]\s*['\"][^'\"\s]{6,}['\"]"
        ),
    ),
    ("url_con_credenciales", re.compile(r"://[^/\s:@]+:[^/\s@]+@")),
    ("clave_privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]


@dataclass(frozen=True)
class Hallazgo:
    archivo: str
    linea: int
    regla: str
    fragmento: str

    def __str__(self) -> str:
        return f"{self.archivo}:{self.linea}: [{self.regla}] {self.fragmento}"


def leer_patrones() -> tuple[list[str], list[str]]:
    incluir, excluir = [], []
    for linea in MANIFIESTO.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        (excluir if linea.startswith("!") else incluir).append(linea.lstrip("!"))
    return incluir, excluir


def _coincide(ruta: str, patron: str) -> bool:
    if patron.endswith("/**"):
        base = patron[:-3]
        if base.startswith("**/"):
            return f"/{base[3:]}/" in f"/{ruta}"
        return ruta.startswith(base + "/")
    if patron.startswith("**/"):
        return fnmatch.fnmatch(ruta.rsplit("/", 1)[-1], patron[3:])
    return fnmatch.fnmatch(ruta, patron)


def archivos_de_entrega(raiz: Path = RAIZ) -> list[str]:
    incluir, excluir = leer_patrones()
    resultado = []
    for archivo in sorted(p for p in raiz.rglob("*") if p.is_file()):
        rel = archivo.relative_to(raiz).as_posix()
        if any(_coincide(rel, p) for p in excluir):
            continue
        if any(_coincide(rel, p) for p in incluir):
            resultado.append(rel)
    return resultado


def problemas_de_seleccion(archivos: list[str]) -> list[str]:
    errores = []
    for rel in archivos:
        if rel.startswith(PROHIBIDOS):
            errores.append(f"{rel}: carpeta prohibida en la entrega")
        nombre = rel.rsplit("/", 1)[-1]
        if nombre != ".env.example" and nombre.endswith(EXTENSIONES_PROHIBIDAS):
            errores.append(f"{rel}: tipo de archivo prohibido en la entrega")
    return errores


def escanear(archivos: list[str], raiz: Path = RAIZ) -> list[Hallazgo]:
    hallazgos = []
    for rel in archivos:
        try:
            texto = (raiz / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binarios (imágenes, fuentes)
        for numero, linea in enumerate(texto.splitlines(), start=1):
            for regla, patron in REGLAS:
                for m in patron.finditer(linea):
                    if regla == "email" and EMAILS_PERMITIDOS.search(m.group(0)):
                        continue
                    hallazgos.append(Hallazgo(rel, numero, regla, m.group(0)[:60]))
    return hallazgos


def main() -> int:
    archivos = archivos_de_entrega()
    errores = problemas_de_seleccion(archivos) + [str(h) for h in escanear(archivos)]
    if errores:
        print("Problemas de entrega:")
        for e in errores:
            print("  -", e)
        return 1
    print(f"OK: {len(archivos)} archivos seleccionados, sin datos sensibles detectados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

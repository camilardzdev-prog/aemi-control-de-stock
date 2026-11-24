"""Ejecuta los tests de JavaScript del navegador con Node (se omite si Node no está instalado)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js no instalado: tests JS omitidos")
def test_aritmetica_exacta_del_navegador():
    resultado = subprocess.run(  # noqa: S603
        [
            shutil.which("node"),
            "--test",
            *sorted(str(a) for a in (RAIZ / "tests" / "js").glob("*.test.mjs")),
        ],
        capture_output=True,
        text=True,
        cwd=RAIZ,
        timeout=120,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

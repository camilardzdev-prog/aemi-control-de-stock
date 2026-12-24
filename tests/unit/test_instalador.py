"""Controles rápidos del instalador de Windows: no instalan nada."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("powershell.exe") or "powershell.exe"
GUIONES = sorted((RAIZ / "instalador").glob("*.ps1"))
solo_windows = pytest.mark.skipif(sys.platform != "win32", reason="Es un instalador de Windows")


def _instalar(*argumentos: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(RAIZ / "instalador" / "instalar.ps1"), "-ModoPrueba", *argumentos],
        capture_output=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL,
    )  # fmt: skip


def test_los_guiones_llevan_bom():
    # Sin BOM, PowerShell 5.1 lee las tildes con otra codificación.
    assert len(GUIONES) == 3
    for guion in GUIONES:
        assert guion.read_bytes().startswith(b"\xef\xbb\xbf"), guion.name


def test_no_saltea_la_verificacion_de_descargas():
    texto = "\n".join(g.read_text(encoding="utf-8-sig") for g in GUIONES)
    assert "--require-hashes" in texto
    for atajo in ("ignore-security-hash", "SkipCertificateCheck", "trusted-host", "DownloadFile"):
        assert atajo not in texto
    # Las únicas direcciones de red son las del propio equipo.
    assert set(re.findall(r"https?://([^/:$\s\"]+)", texto)) == {"127.0.0.1"}


@solo_windows
def test_no_toca_una_carpeta_ajena(tmp_path):
    ajena = tmp_path / "ajena"
    ajena.mkdir()
    (ajena / "importante.txt").write_text("no tocar", encoding="utf-8")
    resultado = _instalar("-Destino", str(ajena))
    assert resultado.returncode == 1
    assert "no la creó este instalador" in resultado.stdout
    assert [a.name for a in ajena.iterdir()] == ["importante.txt"]


@solo_windows
@pytest.mark.parametrize("destino", [r"C:\Windows\Aemi", r"\\servidor\aemi", "C:\\", r"C:\Añó"])
def test_rechaza_destinos_invalidos(destino):
    resultado = _instalar("-Destino", destino)
    assert resultado.returncode == 1
    assert "No se pudo terminar" in resultado.stdout


@solo_windows
def test_no_quita_lo_que_no_instalo():
    # Desde el repositorio no hay marca de instalación: tiene que negarse.
    resultado = subprocess.run(  # noqa: S603
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(RAIZ / "instalador" / "desinstalar.ps1")],
        capture_output=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    assert resultado.returncode == 1
    assert "no se quita nada" in resultado.stdout
    assert (RAIZ / "app").is_dir()

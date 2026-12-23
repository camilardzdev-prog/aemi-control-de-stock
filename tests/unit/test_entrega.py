"""El paquete de entrega no puede arrastrar datos de prueba, credenciales ni rutas personales."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _modulo(nombre="release_check"):
    spec = importlib.util.spec_from_file_location(nombre, RAIZ / "scripts" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = modulo  # requerido por @dataclass
    spec.loader.exec_module(modulo)
    return modulo


def test_manifiesto_no_incluye_carpetas_prohibidas():
    rc = _modulo()
    incluir, _ = rc.leer_patrones()
    for patron in incluir:
        assert not patron.startswith(rc.PROHIBIDOS), patron


def test_seleccion_excluye_instance_tests_devtools(tmp_path):
    rc = _modulo()
    archivos = rc.archivos_de_entrega()
    assert archivos, "el manifiesto no seleccionó ningún archivo"
    assert rc.problemas_de_seleccion(archivos) == []
    assert "wsgi.py" in archivos and ".env.example" in archivos
    assert not any(a.startswith(("instance/", "tests/", "devtools/", "scripts/")) for a in archivos)


def test_archivos_de_entrega_sin_datos_sensibles():
    rc = _modulo()
    hallazgos = rc.escanear(rc.archivos_de_entrega())
    assert hallazgos == [], "\n".join(map(str, hallazgos))


def test_escaner_detecta_casos_reales(tmp_path):
    rc = _modulo()
    (tmp_path / "x.py").write_text(
        'EMAIL = "persona@gmail.com"\n'
        'RUTA = "C:\\\\Users\\\\alguien\\\\cosas"\n'
        'password = "Sup3rS3creta"\n'
        'URL = "mysql://u:clave@host/db"\n'
        'OK = "admin@example.com"\n',
        encoding="utf-8",
    )
    reglas = {h.regla for h in rc.escanear(["x.py"], raiz=tmp_path)}
    assert reglas == {"email", "ruta_personal", "credencial_literal", "url_con_credenciales"}


def test_el_paquete_trae_solo_las_capturas_que_enlaza():
    archivos = set(_modulo().archivos_de_entrega())
    enlazados = set()
    for relativo in (a for a in archivos if a.endswith(".md")):
        carpeta = (RAIZ / relativo).parent
        for destino in re.findall(r"\]\(([^)#:]+)\)", (RAIZ / relativo).read_text("utf-8")):
            assert (carpeta / destino).exists(), f"{relativo}: enlace roto a {destino}"
            enlazados.add((carpeta / destino).resolve().relative_to(RAIZ).as_posix())
    # Las pruebas y la configuración de desarrollo se enlazan, pero están solo en el repositorio.
    solo_repositorio = ("tests/", ".github/", "devtools/", "pyproject.toml")
    faltan = {e for e in enlazados - archivos if not e.startswith(solo_repositorio)}
    assert not faltan, faltan
    assert {a for a in archivos if a.startswith("docs/capturas/")} <= enlazados


def test_la_documentacion_entregada_no_bloquea_el_paquete():
    for relativo in (a for a in _modulo().archivos_de_entrega() if a.endswith(".md")):
        assert "[a completar" not in (RAIZ / relativo).read_text("utf-8").lower(), relativo


def test_sin_licencia_comercial_no_hay_paquete(monkeypatch, capsys):
    entrega = _modulo("build_release")
    actual = (RAIZ / "LICENSE").read_text("utf-8")
    assert entrega.problema_de_licencia("") is not None
    assert entrega.problema_de_licencia("No es Tipo de licencia: comercial") is not None
    assert entrega.problema_de_licencia(f"Texto\n{entrega.LICENCIA_COMERCIAL}\n") is None

    if entrega.problema_de_licencia(actual):  # con la licencia de solo lectura se niega
        monkeypatch.setattr(sys, "argv", ["build_release.py", "--saltear-tests"])
        assert entrega.main() == 1
        assert "falta la licencia comercial" in capsys.readouterr().out

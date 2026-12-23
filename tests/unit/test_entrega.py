"""El paquete de entrega no puede arrastrar datos de prueba, credenciales ni rutas personales."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _modulo():
    spec = importlib.util.spec_from_file_location(
        "release_check", RAIZ / "scripts" / "release_check.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["release_check"] = modulo  # requerido por @dataclass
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
    # docs/CASOS.md enlaza pruebas y aclara que están solo en el repositorio.
    faltan = {e for e in enlazados - archivos if not e.startswith("tests/")}
    assert not faltan, faltan
    assert {a for a in archivos if a.startswith("docs/capturas/")} <= enlazados


def test_la_documentacion_entregada_no_bloquea_el_paquete():
    for relativo in (a for a in _modulo().archivos_de_entrega() if a.endswith(".md")):
        assert "[a completar" not in (RAIZ / relativo).read_text("utf-8").lower(), relativo

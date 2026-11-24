"""Archivos estáticos versionados: caché larga, cambio de versión y rutas seguras."""

from __future__ import annotations

import re

from app import estaticos


def _version(app):
    return app.extensions["estaticos_version"]


def test_la_version_depende_del_contenido(tmp_path):
    (tmp_path / "js").mkdir()
    archivo = tmp_path / "js" / "a.js"
    archivo.write_text("uno", encoding="utf-8")
    v1 = estaticos.calcular_version(tmp_path)
    assert v1 == estaticos.calcular_version(tmp_path)  # estable
    archivo.write_text("dos", encoding="utf-8")
    v2 = estaticos.calcular_version(tmp_path)
    (tmp_path / "js" / "b.js").write_text("", encoding="utf-8")
    v3 = estaticos.calcular_version(tmp_path)
    assert len({v1, v2, v3}) == 3 and all(re.fullmatch(r"[0-9a-f]{12}", v) for v in (v1, v2, v3))


def test_paginas_publicas_usan_urls_versionadas(client, app):
    html = client.get("/login").get_data(as_text=True)
    version = _version(app)
    assert f"/static/v/{version}/css/base.css" in html
    assert f"/static/v/{version}/js/pages/login.js" in html
    assert "/static/css/" not in html and "/static/js/" not in html


def test_version_vigente_con_cache_larga(client, app):
    r = client.get(f"/static/v/{_version(app)}/js/core/api.js")
    assert r.status_code == 200
    assert "javascript" in r.mimetype
    cache = r.headers["Cache-Control"]
    assert "max-age=31536000" in cache and "immutable" in cache and "public" in cache
    # sin sesión: los estáticos son públicos (la pantalla de ingreso los necesita)
    assert client.get(f"/static/v/{_version(app)}/css/login.css").status_code == 200


def test_version_vieja_se_sirve_sin_cache_larga(client):
    r = client.get("/static/v/000000000000/js/core/api.js")
    assert r.status_code == 200
    assert "no-cache" in r.headers["Cache-Control"]
    assert "immutable" not in r.headers["Cache-Control"]


def test_rutas_fuera_de_static_o_inexistentes(client, app):
    v = _version(app)
    for ruta in (
        f"/static/v/{v}/../config.py",
        f"/static/v/{v}/..%2F..%2Fconfig.py",
        f"/static/v/{v}/js/no-existe.js",
    ):
        assert client.get(ruta).status_code == 404, ruta


def test_imports_relativos_de_modulos(app):
    """Los módulos se importan con rutas relativas: así heredan la versión de la página."""
    from pathlib import Path

    raiz = Path(app.static_folder) / "js"
    absolutos = [
        f"{p.relative_to(raiz)}: {linea.strip()}"
        for p in raiz.rglob("*.js")
        for linea in p.read_text(encoding="utf-8").splitlines()
        if re.match(r"\s*import\b.*from\s+[\"'](?!\.\.?/)", linea)
    ]
    assert absolutos == []

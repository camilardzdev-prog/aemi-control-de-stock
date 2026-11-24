"""Comportamiento HTTP del esqueleto: health, errores uniformes, headers, CSRF."""

from __future__ import annotations

from app.services import salud
from tests.conftest import simular_sesion


def test_health_ok(client, monkeypatch):
    monkeypatch.setattr(salud, "base_de_datos_disponible", lambda: True)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "database": "ok"}


def test_health_sin_base_responde_503_sin_detalles(client):
    # Apunta a un puerto sin servidor: debe degradar sin filtrar host/usuario/errores.
    resp = client.get("/api/v1/health")
    assert resp.status_code == 503
    cuerpo = resp.get_json()
    assert cuerpo == {"status": "degradado", "database": "no_disponible"}
    texto = resp.get_data(as_text=True)
    assert "127.0.0.1" not in texto and "test_user" not in texto


def test_headers_de_seguridad(client):
    resp = client.get("/robots.txt")
    h = resp.headers
    assert "default-src 'self'" in h["Content-Security-Policy"]
    assert "'unsafe-inline'" not in h["Content-Security-Policy"]
    assert h["X-Frame-Options"] == "DENY"
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "same-origin"
    assert h["X-Robots-Tag"].startswith("noindex")
    assert len(h["X-Request-ID"]) == 32


def test_robots_bloquea_todo(client):
    resp = client.get("/robots.txt")
    assert resp.status_code == 200
    assert "Disallow: /" in resp.get_data(as_text=True)


def test_api_404_json_con_request_id(client):
    resp = client.get("/api/v1/no-existe")
    assert resp.status_code == 404
    error = resp.get_json()["error"]
    assert error["code"] == "no_encontrado"
    assert error["request_id"] == resp.headers["X-Request-ID"]
    assert resp.headers["Cache-Control"] == "no-store"


def test_pagina_404_html(client):
    resp = client.get("/no-existe")
    assert resp.status_code == 404
    assert resp.mimetype == "text/html"
    assert resp.headers["X-Request-ID"] in resp.get_data(as_text=True)


def test_post_sin_csrf_rechazado(app):
    simular_sesion(app)
    app.add_url_rule("/api/v1/_eco", "eco", lambda: {"ok": True}, methods=["POST"])
    resp = app.test_client().post("/api/v1/_eco", json={})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "csrf_invalido"


def test_error_no_controlado_no_expone_detalles(app):
    def _explota():
        raise RuntimeError("detalle interno secreto")

    simular_sesion(app)
    app.add_url_rule("/api/v1/_explota", "explota", _explota)
    resp = app.test_client().get("/api/v1/_explota")
    assert resp.status_code == 500
    cuerpo = resp.get_data(as_text=True)
    assert "detalle interno secreto" not in cuerpo
    assert "Traceback" not in cuerpo
    assert resp.get_json()["error"]["code"] == "error_interno"


def test_inicio_sin_sesion_redirige_al_login(client):
    resp = client.get("/")
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/login?siguiente=/"


def test_api_sin_sesion_es_401(client):
    resp = client.get("/api/v1/auth/sesion")
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "no_autenticado"


def test_pagina_login_incluye_meta_csrf(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert 'name="csrf-token"' in resp.get_data(as_text=True)
    assert resp.headers["Cache-Control"] == "no-store"

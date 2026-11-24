"""La aplicación debe negarse a arrancar con configuración insegura."""

from __future__ import annotations

import pytest

from app import create_app
from app.config import ConfigError, build_config, build_db_url


def _prod(monkeypatch, secret):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", secret)
    monkeypatch.setenv("DB_NAME", "aemicode_stock")
    monkeypatch.setenv("DB_APP_USER", "stock_app")
    monkeypatch.setenv("DB_APP_PASSWORD", "x")


def test_produccion_valida_arranca_sin_conectarse(entorno_limpio, monkeypatch, secret_fuerte):
    _prod(monkeypatch, secret_fuerte)
    app = create_app()
    assert app.config["APP_ENV"] == "production"
    assert app.config["DEBUG"] is False
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    # Crea la estructura de datos de la instalación
    for sub in ("uploads", "backups", "logs"):
        assert (entorno_limpio / sub).is_dir()


def test_produccion_rechaza_debug(entorno_limpio, monkeypatch, secret_fuerte):
    _prod(monkeypatch, secret_fuerte)
    monkeypatch.setenv("DEBUG", "1")
    with pytest.raises(ConfigError, match="DEBUG"):
        create_app()


@pytest.mark.parametrize("secret", ["", "changeme", "corta", "a" * 64])
def test_produccion_rechaza_secret_ausente_o_debil(entorno_limpio, monkeypatch, secret):
    _prod(monkeypatch, secret)
    with pytest.raises(ConfigError, match="SECRET_KEY"):
        create_app()


def test_produccion_rechaza_usuario_root(entorno_limpio, monkeypatch, secret_fuerte):
    _prod(monkeypatch, secret_fuerte)
    monkeypatch.setenv("DB_APP_USER", "root")
    with pytest.raises(ConfigError, match="root"):
        create_app()


def test_produccion_exige_credenciales_de_base(entorno_limpio, monkeypatch, secret_fuerte):
    _prod(monkeypatch, secret_fuerte)
    monkeypatch.delenv("DB_APP_USER")
    with pytest.raises(ConfigError, match="DB_APP_USER"):
        create_app()


def test_desarrollo_sin_secret_genera_clave_temporal(entorno_limpio, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    cfg, advertencias = build_config({"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"})
    assert len(cfg["SECRET_KEY"]) >= 32
    assert any("SECRET_KEY" in a for a in advertencias)


def test_app_env_invalido(entorno_limpio, monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging")
    with pytest.raises(ConfigError, match="APP_ENV"):
        build_config({"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"})


def test_booleano_invalido(entorno_limpio, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DEBUG", "quizas")
    with pytest.raises(ConfigError, match="DEBUG"):
        build_config({"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"})


def test_zona_horaria_invalida(entorno_limpio, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_TIMEZONE", "Marte/Olympus")
    with pytest.raises(ConfigError, match="APP_TIMEZONE"):
        build_config({"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"})


def test_password_con_caracteres_especiales_se_escapa(entorno_limpio, monkeypatch):
    raro = "p@ss:w/rd#?&%"
    monkeypatch.setenv("DB_NAME", "aemicode_stock")
    monkeypatch.setenv("DB_MIGRATOR_USER", "stock_migrator")
    monkeypatch.setenv("DB_MIGRATOR_PASSWORD", raro)
    url = build_db_url("migrator")
    assert url.password == raro
    assert url.username == "stock_migrator"
    assert raro not in str(url)  # la representación textual oculta la contraseña


def test_env_de_instance_se_carga_sin_pisar_el_entorno(entorno_limpio, monkeypatch):
    (entorno_limpio / ".env").write_text(
        "APP_ENV=development\nAPP_TIMEZONE=UTC\nLOG_LEVEL=WARNING\n", encoding="utf-8"
    )
    monkeypatch.setenv("LOG_LEVEL", "ERROR")  # el entorno real tiene prioridad
    app = create_app({"SQLALCHEMY_DATABASE_URI": "mysql+pymysql://u@h/d"})
    assert app.config["APP_ENV"] == "development"
    assert app.config["APP_TIMEZONE"] == "UTC"
    assert app.config["LOG_LEVEL"] == "ERROR"

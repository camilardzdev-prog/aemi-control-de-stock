"""Fábrica de la aplicación Flask."""

from __future__ import annotations

from flask import Flask

from app.config import build_config, load_env_file, resolve_instance_path


def create_app(overrides: dict | None = None) -> Flask:
    instance_path = resolve_instance_path()
    load_env_file(instance_path)

    # Lanza ConfigError si la configuración es insegura: la app no arranca.
    config, advertencias = build_config(overrides)

    app = Flask(__name__, instance_path=str(instance_path))
    app.config.from_mapping(config)

    from app.json_provider import ProveedorJSON

    app.json = ProveedorJSON(app)

    if app.config["APP_ENV"] != "testing":
        for sub in ("uploads", "backups", "logs"):
            (instance_path / sub).mkdir(parents=True, exist_ok=True)

    from app.logging_config import configure_logging

    configure_logging(app)
    for advertencia in advertencias:
        app.logger.warning(advertencia)

    if app.config["TRUSTED_PROXY_COUNT"]:
        from werkzeug.middleware.proxy_fix import ProxyFix

        n = app.config["TRUSTED_PROXY_COUNT"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    from app.errors import register_error_handlers
    from app.extensions import csrf, db, limiter
    from app.security.auth import init_auth
    from app.security.headers import register_request_id, register_security_headers

    # Orden de los before_request: request_id -> CSRF -> sesión y acceso por defecto.
    register_request_id(app)
    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    init_auth(app)
    register_security_headers(app)
    register_error_handlers(app)

    @app.context_processor
    def _contexto_plantillas():
        from flask import g

        from app import marca
        from app.security.permisos import ETIQUETAS_ROL, permisos_de

        return {
            "marca": marca,
            "app_version": app.config["APP_VERSION"],
            "permisos_usuario": permisos_de(g.get("usuario_rol")),
            "etiqueta_rol": ETIQUETAS_ROL.get(g.get("usuario_rol") or "", ""),
        }

    from app import models  # noqa: F401  (registra los modelos en el metadata)
    from app.api.v1 import bp as api_v1
    from app.pages import bp as pages

    app.register_blueprint(api_v1)
    app.register_blueprint(pages)

    from app import estaticos

    estaticos.registrar(app)

    from app.cli import register_cli

    register_cli(app)
    return app

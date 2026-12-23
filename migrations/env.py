"""Entorno de Alembic.

- Online: se conecta con el usuario de MIGRACIONES (DB_MIGRATOR_USER), nunca con el de la app.
- Offline (``--sql``): genera el SQL para revisión sin conectarse a ninguna base.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (registra todas las tablas en el metadata)
from app.config import (
    ConfigError,
    build_db_url,
    engine_options,
    load_env_file,
    resolve_instance_path,
)
from app.extensions import db

config = context.config
if config.config_file_name is not None and config.attributes.get("configurar_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = db.metadata

load_env_file(resolve_instance_path())


def run_migrations_offline() -> None:
    context.configure(
        dialect_name="mysql",
        dialect_opts={"paramstyle": "named"},
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = config.attributes.get("url")
    if url is None:
        # Un ``connection`` se ignoraría y se migraría la base de instance/.env. Lo mismo
        # pasaría en una prueba que se olvidó de indicar su base temporal.
        if "connection" in config.attributes or os.environ.get("APP_ENV") == "testing":
            raise SystemExit(
                "No se puede migrar: indicá la base en cfg.attributes['url']. "
                "No se tocó la base de la instalación."
            )
        try:
            url = build_db_url("migrator")
        except ConfigError as exc:
            raise SystemExit(f"No se puede migrar: {exc}") from exc

    opciones = engine_options()
    engine = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args=opciones["connect_args"],
    )
    with engine.connect() as conexion:
        context.configure(
            connection=conexion,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

"""Alembic environment for MasterData 360.

The connection URL comes from the ``DATABASE_URL`` environment
variable when set (handy in CI and one-off containers); otherwise it
is built from the same ``DATABASE_*`` settings the API uses, so
``alembic upgrade head`` targets exactly the database the app would.

The staging tables live in the ``mdm_staging`` schema, so
``include_schemas`` is on for autogenerate. The ``alembic_version``
table stays in the default (``public``) schema on purpose: Alembic
creates it before running the first migration, and ``mdm_staging``
does not exist yet at that point.
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.database.base import Base

# Importing the models registers every table on Base.metadata, which
# is what autogenerate diffs against the live database.
import app.models.golden  # noqa: F401
import app.models.ingestion  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url(*, offline: bool = False) -> str:
    """Resolve the URL migrations should run against."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    try:
        from app.database.session import DATABASE_URL
    except Exception:
        if offline:
            # Offline (--sql) mode never connects; a placeholder is
            # enough to render PostgreSQL-flavoured DDL.
            return "postgresql+psycopg://"
        raise
    return DATABASE_URL.render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL, no DBAPI)."""
    context.configure(
        url=get_database_url(offline=True),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode against a live connection."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

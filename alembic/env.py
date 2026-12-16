import os
from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from bronze.models import Base  # importe aussi les 5 modèles Bronze
import silver.models  # noqa: F401  ajoute les tables Silver au même Base.metadata
import gold.models  # noqa: F401  idem pour le Gold

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


SCHEMAS = {"bronze", "silver", "gold"}


def include_name(name, type_, parent_names):
    """Limite l'autogénération aux tables attendues des schémas bronze, silver et gold (n'en supprime jamais d'autres)."""
    if type_ == "schema":
        return name in (None, *SCHEMAS)
    if type_ == "table":
        schema = parent_names["schema_name"]
        return schema in SCHEMAS and f"{schema}.{name}" in target_metadata.tables
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=os.environ["DATABASE_URL"],
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # URL lue dans l'environnement (.env), jamais dans alembic.ini
    engine = create_engine(os.environ["DATABASE_URL"], poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

from logging.config import fileConfig
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy import pool
from alembic import context
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Add project root to Python path for model imports
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Import models for autogenerate support
from app.dbmodels.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

env_path = Path(__file__).resolve().parents[1] / ".env"
if not env_path.exists():
    env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(env_path)

configured_url = os.getenv("DATABASE_URL")
database_url = make_url(configured_url) if configured_url else URL.create(
    "postgresql",
    username=os.getenv("DB_USER", "postgres"),
    password=os.getenv("DB_PASSWORD", ""),
    host=os.getenv("DB_HOST", "localhost"),
    port=int(os.getenv("DB_PORT", "5432")),
    database=os.getenv("DB_NAME", "customercalling"),
)


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()

def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)


def _create_database_if_missing(engine: Engine, db_name: str) -> None:
    maintenance_engine = create_engine(
        engine.url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=pool.NullPool,
    )
    try:
        with maintenance_engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                {"db_name": db_name},
            ).scalar_one_or_none()
            if exists is not None:
                return

            # Quote the identifier directly because this SQL is sent without
            # DBAPI parameter interpolation.
            identifier = '"' + db_name.replace('"', '""') + '"'
            try:
                connection.exec_driver_sql(
                    f"CREATE DATABASE {identifier}",
                    execution_options={"no_parameters": True},
                )
            except DBAPIError as error:
                if _sqlstate(error) != "42P04":  # Another installer created it.
                    raise
    finally:
        maintenance_engine.dispose()


def run_migrations_online() -> None:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    try:
        try:
            connection = engine.connect()
        except OperationalError as error:
            if (
                engine.dialect.name != "postgresql"
                or not database_url.database
                or database_url.database == "postgres"
                or _sqlstate(error) not in (None, "3D000")
            ):
                raise
            # Some PostgreSQL drivers omit SQLSTATE on connection failure.
            # Check the server catalog before issuing any DDL.
            _create_database_if_missing(engine, database_url.database)
            connection = engine.connect()

        with connection:
            context.configure(
                connection=connection, target_metadata=target_metadata
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

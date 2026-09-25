from logging.config import fileConfig
import os
from urllib.parse import quote_plus

from alembic import context
from sqlalchemy import create_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Sem autogenerate: migrations são SQL explícito (op.execute), como no Alembic do SQL Server.
target_metadata = None


def _url() -> str:
    dsn = os.getenv("PG_DSN")
    if dsn:
        return dsn
    host, name = os.getenv("PG_HOST"), os.getenv("PG_NAME")
    user, pwd = os.getenv("PG_USER"), os.getenv("PG_PASSWORD")
    if not all([host, name, user, pwd]):
        raise RuntimeError("Defina PG_DSN ou PG_HOST/PG_NAME/PG_USER/PG_PASSWORD (e opcionalmente PG_PORT).")
    return f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(pwd)}@{host}:{os.getenv('PG_PORT', '5432')}/{name}"


if context.is_offline_mode():
    raise RuntimeError("Modo offline do Alembic não é suportado neste projeto.")

with create_engine(_url()).connect() as connection:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()

from logging.config import fileConfig

from alembic import context

# Reaproveita o engine já existente do projeto (mesmas env vars DB_* que a API usa)
# em vez de duplicar a lógica de connection string pela terceira vez — ver db.py e
# scripts/_conexoes.py. Exige rodar `alembic` a partir de src/ (mesmo diretório de
# onde a API/uvicorn já roda), para `api` ser importável — ver prepend_sys_path no
# alembic.ini.
from api.services.db import get_engine

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Sem models declarativos — o projeto não usa ORM em lugar nenhum (todas as queries
# são SQL cru via api/services/db.py). Migrations usam op.execute(sa.text(...)), não
# autogenerate, então não há MetaData para comparar.
target_metadata = None


def run_migrations_online() -> None:
    """Modo offline não é suportado de propósito — este projeto não gera SQL sem
    banco reachable; sempre roda com uma conexão real."""
    connectable = get_engine()

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError(
        "Modo offline do Alembic não é suportado neste projeto — rode com um "
        "banco acessível (mesmas env vars DB_* da API)."
    )
else:
    run_migrations_online()

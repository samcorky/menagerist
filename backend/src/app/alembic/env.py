import asyncio
from logging.config import fileConfig
from typing import TYPE_CHECKING

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection
from app.modules.collections.adapters.persistence import models as collection_models  # noqa: F401
from app.modules.enrichment.adapters.persistence import models as enrichment_models  # noqa: F401
from app.modules.graph.adapters.persistence import models as graph_models  # noqa: F401
from app.modules.identity.adapters.persistence import models as identity_models  # noqa: F401
from app.modules.media.adapters.persistence import models as media_models  # noqa: F401
from app.modules.memory.adapters.persistence import models as memory_models  # noqa: F401
from app.modules.presets.adapters.persistence import models as preset_models  # noqa: F401
from app.modules.scheduling.adapters.persistence import models as scheduling_models  # noqa: F401
from app.modules.settings.adapters.persistence import models as settings_models  # noqa: F401
from app.modules.system.adapters.persistence import models as system_models  # noqa: F401
from app.modules.transfer.adapters.persistence import models as transfer_models  # noqa: F401
from app.modules.views.adapters.persistence import models as view_models  # noqa: F401
from app.platform import short_lived_store as short_lived_models  # noqa: F401
from app.platform.alembic_runner import set_database_url
from app.platform.database import Base

# this is the Alembic Config object, which provides access to values within
# the .ini file in use.
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

set_database_url(config)

# `graph_models`/`media_models` above register their tables on `Base.metadata`
# before autogenerate runs - every future module's persistence models get the
# same import added here, per `backend/README.md`'s single-environment convention.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode, emitting SQL without a live connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Configure the migration context against an already-open connection."""
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and associate a connection with the migration context."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode, against a live async connection."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

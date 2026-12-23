"""Migrations read DATABASE_URL only, so they need no other application settings."""

import os
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.types import UserDefinedType

from app.models import Base

config = context.config
if config.config_file_name and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

url = config.attributes.get("database_url") or os.environ["DATABASE_URL"]


# Created by migrations and deliberately not mapped by the ORM.
UNMAPPED = {("column", "geo"), ("index", "ix_properties_geo")}


class _Geography(UserDefinedType[str]):
    """Lets reflection recognise the PostGIS column that the ORM does not map."""

    cache_ok = True

    def __init__(self, *_: object) -> None:
        pass


ischema_names.setdefault("geography", _Geography)


def include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    # Tables owned by PostGIS are not ours to manage.
    if type_ == "table":
        return name in Base.metadata.tables
    return (type_, name) not in UNMAPPED


def run_migrations() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            compare_type=True,
            compare_server_default=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    run_migrations()

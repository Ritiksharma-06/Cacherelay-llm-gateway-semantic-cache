from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings


class Base(DeclarativeBase):
    pass


def create_engine(settings: Settings, *, identity_only: bool = False) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_pre_ping=True,
        # One identity SELECT has one PostgreSQL statement snapshot. Avoid
        # explicit transaction round trips on both pre-ping and this read.
        isolation_level="AUTOCOMMIT" if identity_only else None,
        hide_parameters=True,
        connect_args={"timeout": settings.db_pool_timeout_seconds, "command_timeout": 30},
    )

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings
from app.db.base import Base

engine = create_async_engine(settings.database_url, pool_pre_ping=True, echo=settings.debug)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

async def get_db():
    """Yield one request-scoped async database session."""
    async with AsyncSessionLocal() as session:
        yield session

async def create_tables_for_local_development():
    """Create missing tables from SQLAlchemy metadata at application startup."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

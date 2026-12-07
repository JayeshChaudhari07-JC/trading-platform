import os

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool
from app.config import settings

# Use NullPool for PostgreSQL / external test databases. asyncpg connections
# are bound to the event loop that created them; a pooled (QueuePool)
# connection reused across TestClient requests (which run in different loops)
# raises "Future attached to a different loop". NullPool opens and closes a
# connection within the same request/loop, avoiding cross-loop reuse.
# NullPool only for the test harness (USE_EXTERNAL_DB=1). Production keeps
# the default QueuePool (single uvicorn event loop, no cross-loop issue).
_use_null_pool = os.environ.get("USE_EXTERNAL_DB") == "1"

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    poolclass=NullPool if _use_null_pool else None,
    connect_args=settings.DATABASE_CONNECT_ARGS,
)

AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session

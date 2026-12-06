import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DATABASE_URL = os.environ.get("DATABASE_URL", "")
IS_POSTGRES = "postgres" in DATABASE_URL.lower()

pytestmark = pytest.mark.skipif(
    not IS_POSTGRES,
    reason="PostgreSQL test database required; SQLite tests are not PostgreSQL concurrency proof.",
)


@pytest.mark.asyncio
async def test_postgres_same_symbol_concurrency_placeholder():
    """
    Strategy for Neon TEST only (never production):

    1. Set DATABASE_URL to the isolated Neon TEST database.
    2. Run migrations with `alembic upgrade head`.
    3. Seed one portfolio row with limited capital.
    4. Create two SignalHistory rows for the same symbol.
    5. Open two AsyncSession instances and call open_position concurrently.
    6. Expect exactly one success and one HTTP 409.
    7. Verify one OPEN position and one capital reservation.
    8. Verify no orphan SignalHistory row when position creation fails.

    This test is intentionally skipped in the default SQLite suite.
    """
    assert IS_POSTGRES
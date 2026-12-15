"""
Retry-safe monthly/yearly leave accrual runner.

Usage (PowerShell):
    $env:BOOTSTRAP_ADMIN_EMAIL="admin@example.com"
    python -m scripts.run_accrual --date 2025-04-30

Usage (bash):
    python -m scripts.run_accrual --date 2025-04-30

The --date flag is the period-closing date (last day of the month for MONTHLY,
last day of the year for YEARLY). Defaults to today when omitted.

The accrual_period_key unique constraint makes this safe to re-run; already-posted
periods are skipped automatically.
"""

import asyncio
import argparse
import sys
import os
from datetime import date

# Allow running as `python -m scripts.run_accrual` from the project root.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import select
from app.db.session import AsyncSessionLocal
from app.models import User
from app.services.accrual import accrue_period


async def main(period_date: date) -> None:
    async with AsyncSessionLocal() as db:
        # Resolve the admin actor; accrual transactions are recorded with this user.
        admin_email = os.getenv("BOOTSTRAP_ADMIN_EMAIL")
        actor = None
        if admin_email:
            actor = (await db.execute(
                select(User).where(User.email == admin_email.lower())
            )).scalar_one_or_none()
        if not actor:
            print(
                "WARNING: BOOTSTRAP_ADMIN_EMAIL not set or user not found. "
                "Accrual transactions will be recorded without an actor_user_id.",
                file=sys.stderr,
            )
        actor_id = actor.id if actor else None
        posted = await accrue_period(db, period_date, actor_id)
        print(f"Accrual complete for period closing {period_date}. Transactions posted: {posted}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Post leave accrual for a period-closing date.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=date.today(),
        help="Period-closing date in ISO-8601 format (e.g. 2025-04-30). Defaults to today.",
    )
    args = parser.parse_args()
    asyncio.run(main(args.date))

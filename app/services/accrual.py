"""Retry-safe leave accrual posting service.

The organization must schedule this command after the configured period closes. Eligibility,
joiner/exit proration, and carry-forward are deliberately not inferred by this baseline TDD.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import LeavePolicy, Employee, LeaveBalance, LeaveTransaction

async def accrue_period(db: AsyncSession, period_date: date, actor_user_id):
    """Post one ledger accrual per active employee/policy/period; unique key protects retries."""
    policies = (await db.execute(select(LeavePolicy).where(LeavePolicy.is_active.is_(True), LeavePolicy.effective_from <= period_date, (LeavePolicy.effective_to.is_(None) | (LeavePolicy.effective_to >= period_date)), LeavePolicy.accrual_frequency.in_(["MONTHLY", "YEARLY"])))).scalars().all()
    posted = 0
    for policy in policies:
        period_key = period_date.strftime("%Y-%m" if policy.accrual_frequency == "MONTHLY" else "%Y")
        employees = (await db.execute(select(Employee).where(Employee.employment_status == "ACTIVE"))).scalars().all()
        for employee in employees:
            key = f"{employee.id}:{policy.leave_type_id}:{policy.accrual_frequency}:{period_key}"
            prior = (await db.execute(select(LeaveTransaction).where(LeaveTransaction.accrual_period_key == key))).scalar_one_or_none()
            if prior: continue
            balance = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == employee.id, LeaveBalance.leave_type_id == policy.leave_type_id).with_for_update())).scalar_one_or_none()
            if not balance:
                balance = LeaveBalance(employee_id=employee.id, leave_type_id=policy.leave_type_id); db.add(balance); await db.flush()
            amount = Decimal(str(policy.accrual_amount))
            if policy.max_balance is not None:
                available = Decimal(str(balance.available_balance or 0))
                amount = max(Decimal("0"), min(amount, Decimal(str(policy.max_balance)) - available))
            if amount <= 0: continue
            balance.accrued_balance = Decimal(str(balance.accrued_balance or 0)) + amount
            balance.available_balance = Decimal(str(balance.available_balance or 0)) + amount
            db.add(LeaveTransaction(employee_id=employee.id, leave_type_id=policy.leave_type_id, transaction_type="ACCRUAL", quantity=amount, effective_date=period_date, accrual_period_key=key, reason=f"{policy.accrual_frequency} accrual for {period_key}", created_by=actor_user_id))
            posted += 1
    await db.commit()
    return posted

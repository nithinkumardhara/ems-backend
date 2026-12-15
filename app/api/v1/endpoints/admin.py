"""
Admin module — full administrative control plane.

Covers:
  - Leave Types CRUD
  - Leave Policies CRUD
  - Holiday Calendars CRUD
  - Holidays CRUD
  - Role listing
  - User listing and role assignment / revocation
  - Admin-forced password reset
  - Admin-wide leave balance and transaction views
"""

from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models import (
    User, UserRole, Role,
    LeaveType, LeavePolicy, LeaveBalance, LeaveTransaction,
    HolidayCalendar, Holiday, AuditLog,
)
from app.schemas.leave import LeaveTypeIn, LeavePolicyIn
from app.core.dependencies import current_user, require_roles
from app.core.security import hash_password

router = APIRouter(tags=["Admin"])


# ── Pydantic Schemas (admin-local) ────────────────────────────────────────────

class HolidayCalendarIn(BaseModel):
    name: str
    timezone: str = "Asia/Kolkata"
    is_default: bool = False


class HolidayIn(BaseModel):
    holiday_date: date
    name: str
    is_optional: bool = False
    holiday_calendar_id: int | None = None  # falls back to default calendar if omitted


class RoleAssignIn(BaseModel):
    role_name: str


class PasswordResetIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


# ── Helper ────────────────────────────────────────────────────────────────────

async def resolve_calendar(db: AsyncSession, calendar_id: int | None) -> HolidayCalendar | None:
    """Return the requested calendar or fall back to the default one."""
    if calendar_id:
        return await db.get(HolidayCalendar, calendar_id)
    return (await db.execute(
        select(HolidayCalendar).where(
            HolidayCalendar.is_default.is_(True),
            HolidayCalendar.is_active.is_(True),
        )
    )).scalar_one_or_none()


# ── Leave Types ───────────────────────────────────────────────────────────────

@router.post("/leave-types", status_code=201)
async def create_leave_type(
    data: LeaveTypeIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Create a new leave type (e.g., Annual Leave, Sick Leave)."""
    row = LeaveType(name=data.name, unit_type=data.unit_type, is_paid=data.is_paid)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_TYPE_CREATED",
        entity_type="LEAVE_TYPE", entity_id=str(row.id),
        after_json={"name": row.name},
    ))
    await db.commit()
    return {"id": row.id, "name": row.name, "unit_type": row.unit_type, "is_paid": row.is_paid}


@router.get("/leave-types")
async def list_leave_types(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all active leave types."""
    rows = (await db.execute(
        select(LeaveType).where(LeaveType.is_active.is_(True))
    )).scalars().all()
    return [
        {"id": x.id, "name": x.name, "unit_type": x.unit_type, "is_paid": x.is_paid}
        for x in rows
    ]


@router.put("/leave-types/{leave_type_id}")
async def update_leave_type(
    leave_type_id: int,
    data: LeaveTypeIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update an existing leave type."""
    row = await db.get(LeaveType, leave_type_id)
    if not row:
        raise HTTPException(404, "Leave type not found")
    before = {"name": row.name}
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_TYPE_UPDATED",
        entity_type="LEAVE_TYPE", entity_id=str(row.id),
        before_json=before,
    ))
    await db.commit()
    return {"success": True, "message": "Leave type updated"}


@router.delete("/leave-types/{leave_type_id}")
async def deactivate_leave_type(
    leave_type_id: int,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a leave type. Existing balances and requests are unaffected."""
    row = await db.get(LeaveType, leave_type_id)
    if not row:
        raise HTTPException(404, "Leave type not found")
    if not row.is_active:
        raise HTTPException(409, "Leave type is already inactive")
    row.is_active = False
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_TYPE_DEACTIVATED",
        entity_type="LEAVE_TYPE", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "message": "Leave type deactivated"}


# ── Leave Policies ────────────────────────────────────────────────────────────

@router.post("/leave-policies", status_code=201)
async def create_policy(
    data: LeavePolicyIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Create an accrual policy for a leave type. Only one active open-ended policy
    per leave type is permitted (Phase-1 constraint).
    """
    if not await db.get(LeaveType, data.leave_type_id):
        raise HTTPException(404, "Leave type not found")
    current = (await db.execute(
        select(LeavePolicy).where(
            LeavePolicy.leave_type_id == data.leave_type_id,
            LeavePolicy.is_active.is_(True),
            LeavePolicy.effective_to.is_(None),
        )
    )).scalar_one_or_none()
    if current:
        raise HTTPException(409, "An active open-ended policy already exists for this leave type")
    row = LeavePolicy(**data.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row)
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_POLICY_CREATED",
        entity_type="LEAVE_POLICY", entity_id=str(row.id),
    ))
    await db.commit()
    return {"id": row.id, "leave_type_id": row.leave_type_id, "accrual_frequency": row.accrual_frequency}


@router.get("/leave-policies")
async def list_policies(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all active leave policies."""
    rows = (await db.execute(
        select(LeavePolicy).where(LeavePolicy.is_active.is_(True))
    )).scalars().all()
    return [
        {
            "id": x.id, "leave_type_id": x.leave_type_id,
            "accrual_frequency": x.accrual_frequency,
            "accrual_amount": float(x.accrual_amount),
            "effective_from": x.effective_from,
            "effective_to": x.effective_to,
            "max_balance": float(x.max_balance) if x.max_balance else None,
            "working_hours_per_day": float(x.working_hours_per_day),
        }
        for x in rows
    ]


@router.put("/leave-policies/{policy_id}")
async def update_policy(
    policy_id: int,
    data: LeavePolicyIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update an existing leave policy (amounts, caps, dates)."""
    row = await db.get(LeavePolicy, policy_id)
    if not row:
        raise HTTPException(404, "Policy not found")
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_POLICY_UPDATED",
        entity_type="LEAVE_POLICY", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "message": "Policy updated"}


@router.delete("/leave-policies/{policy_id}")
async def deactivate_policy(
    policy_id: int,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a leave policy. Active employee balances are unaffected."""
    row = await db.get(LeavePolicy, policy_id)
    if not row:
        raise HTTPException(404, "Policy not found")
    if not row.is_active:
        raise HTTPException(409, "Policy is already inactive")
    row.is_active = False
    db.add(AuditLog(
        actor_user_id=user.id, action="LEAVE_POLICY_DEACTIVATED",
        entity_type="LEAVE_POLICY", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "message": "Policy deactivated"}


# ── Holiday Calendars ─────────────────────────────────────────────────────────

@router.post("/holiday-calendars", status_code=201)
async def create_holiday_calendar(
    data: HolidayCalendarIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a holiday calendar. If is_default=True, all existing default calendars
    are demoted first so only one default exists at a time.
    """
    if data.is_default:
        existing_defaults = (await db.execute(
            select(HolidayCalendar).where(HolidayCalendar.is_default.is_(True))
        )).scalars().all()
        for cal in existing_defaults:
            cal.is_default = False
    row = HolidayCalendar(name=data.name, timezone=data.timezone, is_default=data.is_default)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    db.add(AuditLog(
        actor_user_id=user.id, action="HOLIDAY_CALENDAR_CREATED",
        entity_type="HOLIDAY_CALENDAR", entity_id=str(row.id),
        after_json={"name": row.name, "is_default": row.is_default},
    ))
    await db.commit()
    return {"id": row.id, "name": row.name, "timezone": row.timezone, "is_default": row.is_default}


@router.get("/holiday-calendars")
async def list_holiday_calendars(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all active holiday calendars."""
    rows = (await db.execute(
        select(HolidayCalendar).where(HolidayCalendar.is_active.is_(True))
    )).scalars().all()
    return [
        {"id": x.id, "name": x.name, "timezone": x.timezone, "is_default": x.is_default}
        for x in rows
    ]


@router.put("/holiday-calendars/{calendar_id}")
async def update_holiday_calendar(
    calendar_id: int,
    data: HolidayCalendarIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update a holiday calendar's name, timezone, or default status."""
    row = await db.get(HolidayCalendar, calendar_id)
    if not row:
        raise HTTPException(404, "Holiday calendar not found")
    if data.is_default and not row.is_default:
        existing_defaults = (await db.execute(
            select(HolidayCalendar).where(HolidayCalendar.is_default.is_(True))
        )).scalars().all()
        for cal in existing_defaults:
            cal.is_default = False
    row.name = data.name
    row.timezone = data.timezone
    row.is_default = data.is_default
    db.add(AuditLog(
        actor_user_id=user.id, action="HOLIDAY_CALENDAR_UPDATED",
        entity_type="HOLIDAY_CALENDAR", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "id": row.id, "name": row.name}


# ── Holidays ──────────────────────────────────────────────────────────────────

@router.post("/holidays", status_code=201)
async def create_holiday(
    data: HolidayIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Add a holiday to a calendar (default calendar used when calendar_id is omitted)."""
    calendar = await resolve_calendar(db, data.holiday_calendar_id)
    if not calendar:
        raise HTTPException(422, "No default holiday calendar found. Create one first.")
    row = Holiday(
        holiday_calendar_id=calendar.id,
        holiday_date=data.holiday_date,
        name=data.name,
        is_optional=data.is_optional,
    )
    db.add(row)
    db.add(AuditLog(
        actor_user_id=user.id, action="HOLIDAY_CREATED",
        entity_type="HOLIDAY", entity_id=str(row.id) if row.id else "pending",
    ))
    await db.commit()
    await db.refresh(row)
    return {"id": row.id, "holiday_date": row.holiday_date, "name": row.name, "is_optional": row.is_optional}


@router.get("/holidays")
async def list_holidays(
    calendar_id: int | None = None,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    List active holidays. Optionally filter by calendar_id;
    defaults to the default calendar when omitted.
    """
    stmt = select(Holiday).where(Holiday.is_active.is_(True)).order_by(Holiday.holiday_date)
    if calendar_id:
        stmt = stmt.where(Holiday.holiday_calendar_id == calendar_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {"id": x.id, "date": x.holiday_date, "name": x.name, "is_optional": x.is_optional}
        for x in rows
    ]


@router.put("/holidays/{holiday_id}")
async def update_holiday(
    holiday_id: int,
    data: HolidayIn,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update a holiday's date, name, or optional flag."""
    row = await db.get(Holiday, holiday_id)
    if not row:
        raise HTTPException(404, "Holiday not found")
    before = {"holiday_date": str(row.holiday_date), "name": row.name}
    row.holiday_date = data.holiday_date
    row.name = data.name
    row.is_optional = data.is_optional
    db.add(AuditLog(
        actor_user_id=user.id, action="HOLIDAY_UPDATED",
        entity_type="HOLIDAY", entity_id=str(row.id), before_json=before,
    ))
    await db.commit()
    return {"success": True, "message": "Holiday updated"}


@router.delete("/holidays/{holiday_id}")
async def delete_holiday(
    holiday_id: int,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a holiday by marking it inactive."""
    row = await db.get(Holiday, holiday_id)
    if not row:
        raise HTTPException(404, "Holiday not found")
    row.is_active = False
    db.add(AuditLog(
        actor_user_id=user.id, action="HOLIDAY_DEACTIVATED",
        entity_type="HOLIDAY", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "message": "Holiday deactivated"}


# ── Role Management ───────────────────────────────────────────────────────────

@router.get("/roles")
async def list_roles(
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """List all roles defined in the system."""
    rows = (await db.execute(select(Role))).scalars().all()
    return [{"id": x.id, "name": x.name} for x in rows]


@router.post("/users/{user_id}/roles", status_code=201)
async def assign_role(
    user_id: int,
    data: RoleAssignIn,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Assign a role to a user. Idempotent — silently succeeds if role already assigned."""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    role = (await db.execute(
        select(Role).where(Role.name == data.role_name.upper())
    )).scalar_one_or_none()
    if not role:
        raise HTTPException(404, f"Role '{data.role_name}' not found")

    changed = False
    existing = await db.get(UserRole, (user_id, role.id))
    if not existing:
        db.add(UserRole(user_id=user_id, role_id=role.id))
        db.add(AuditLog(
            actor_user_id=admin.id, action="ROLE_ASSIGNED",
            entity_type="USER", entity_id=str(user_id),
            after_json={"role": data.role_name.upper()},
        ))
        changed = True

    if role.name == "MANAGER":
        employee_role = (await db.execute(
            select(Role).where(Role.name == "EMPLOYEE")
        )).scalar_one_or_none()
        if employee_role:
            employee_assignment = await db.get(
                UserRole, (user_id, employee_role.id)
            )
            if employee_assignment:
                await db.delete(employee_assignment)
                db.add(AuditLog(
                    actor_user_id=admin.id, action="ROLE_REVOKED",
                    entity_type="USER", entity_id=str(user_id),
                    after_json={"role": "EMPLOYEE"},
                ))
                changed = True

    if changed:
        await db.commit()
    return {"success": True, "message": f"Role '{data.role_name.upper()}' assigned"}


@router.delete("/users/{user_id}/roles/{role_name}")
async def revoke_role(
    user_id: int,
    role_name: str,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Revoke a role from a user."""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    role = (await db.execute(
        select(Role).where(Role.name == role_name.upper())
    )).scalar_one_or_none()
    if not role:
        raise HTTPException(404, f"Role '{role_name}' not found")
    link = await db.get(UserRole, (user_id, role.id))
    if not link:
        raise HTTPException(404, "User does not have this role")
    await db.delete(link)
    db.add(AuditLog(
        actor_user_id=admin.id, action="ROLE_REVOKED",
        entity_type="USER", entity_id=str(user_id),
        after_json={"role": role_name.upper()},
    ))
    await db.commit()
    return {"success": True, "message": f"Role '{role_name.upper()}' revoked"}


# ── User Management ───────────────────────────────────────────────────────────

@router.get("/users")
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, pattern="^(ACTIVE|DISABLED)$"),
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    List all system users with their email and account status.
    Optionally filter by status (ACTIVE | DISABLED).
    """
    stmt = select(User)
    if status:
        stmt = stmt.where(User.status == status)
    stmt = stmt.order_by(User.email).offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": x.id, "email": x.email,
                "status": x.status, "last_login_at": x.last_login_at,
            }
            for x in rows
        ],
        "page": page,
        "page_size": page_size,
    }


@router.get("/users/{user_id}")
async def get_user(
    user_id: int,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Get full profile of a user including their assigned roles."""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    roles = (await db.execute(
        select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)
    )).scalars().all()
    return {
        "id": target.id, "email": target.email,
        "status": target.status, "last_login_at": target.last_login_at,
        "roles": sorted(roles),
    }


@router.patch("/users/{user_id}/status")
async def update_user_status(
    user_id: int,
    status: str = Query(..., pattern="^(ACTIVE|DISABLED)$"),
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Enable or disable a user account without touching the employee record."""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if admin.id == user_id and status == "DISABLED":
        raise HTTPException(422, "An admin cannot disable their own account")
    before = target.status
    target.status = status
    db.add(AuditLog(
        actor_user_id=admin.id, action="USER_STATUS_CHANGED",
        entity_type="USER", entity_id=str(user_id),
        before_json={"status": before}, after_json={"status": status},
    ))
    await db.commit()
    return {"success": True, "user_id": user_id, "status": status}


@router.post("/users/{user_id}/reset-password")
async def admin_reset_password(
    user_id: int,
    data: PasswordResetIn,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Force-reset a user's password. The user must change it on next login
    (enforcement is a UI/application-level concern not managed here).
    """
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    target.password_hash = hash_password(data.new_password)
    db.add(AuditLog(
        actor_user_id=admin.id, action="ADMIN_PASSWORD_RESET",
        entity_type="USER", entity_id=str(user_id),
    ))
    await db.commit()
    return {"success": True, "message": "Password has been reset"}


# ── Admin-wide Leave Balance & Transaction Views ───────────────────────────────

@router.get("/leave-balances")
async def all_leave_balances(
    employee_id: int | None = None,
    leave_type_id: int | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Admin-wide view of all employee leave balances.
    Optionally filter by employee_id or leave_type_id.
    """
    from app.models import LeaveBalance  # already imported above, explicit for clarity
    stmt = select(LeaveBalance)
    if employee_id:
        stmt = stmt.where(LeaveBalance.employee_id == employee_id)
    if leave_type_id:
        stmt = stmt.where(LeaveBalance.leave_type_id == leave_type_id)
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "employee_id": x.employee_id,
                "leave_type_id": x.leave_type_id,
                "opening": float(x.opening_balance or 0),
                "accrued": float(x.accrued_balance or 0),
                "used": float(x.used_balance or 0),
                "adjusted": float(x.adjusted_balance or 0),
                "available": float(x.available_balance or 0),
            }
            for x in rows
        ],
        "page": page,
        "page_size": page_size,
    }


@router.get("/leave-transactions")
async def all_leave_transactions(
    employee_id: int | None = None,
    leave_type_id: int | None = None,
    transaction_type: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Admin-wide leave ledger. Filter by employee, leave type, or transaction type
    (OPENING, ACCRUAL, DEDUCTION, ADJUSTMENT, REVERSAL, CARRY_FORWARD).
    """
    stmt = select(LeaveTransaction).order_by(LeaveTransaction.created_at.desc())
    if employee_id:
        stmt = stmt.where(LeaveTransaction.employee_id == employee_id)
    if leave_type_id:
        stmt = stmt.where(LeaveTransaction.leave_type_id == leave_type_id)
    if transaction_type:
        stmt = stmt.where(LeaveTransaction.transaction_type == transaction_type.upper())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": x.id,
                "employee_id": x.employee_id,
                "leave_type_id": x.leave_type_id,
                "type": x.transaction_type,
                "quantity": float(x.quantity),
                "effective_date": x.effective_date,
                "reason": x.reason,
                "created_at": x.created_at,
            }
            for x in rows
        ],
        "page": page,
        "page_size": page_size,
    }

"""
Reports module — read-only analytics and audit queries for ADMIN users.

Endpoints:
  - Daily / Monthly attendance aggregates
  - Per-employee attendance report (ADMIN or MANAGER)
  - Leave summary (all statuses)
  - Per-employee leave history (ADMIN or MANAGER)
  - Pending approvals
  - Audit log search
"""

from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models import (
    User, Employee, AttendanceSession, LeaveRequest,
    LeaveBalance, ApprovalRequest, AuditLog, EmployeeReporting,
)
from app.core.dependencies import current_user, require_roles, role_names

router = APIRouter(tags=["Reports and Audit"])


# ── Attendance Reports ────────────────────────────────────────────────────────

@router.get("/reports/attendance/daily")
async def daily_attendance(
    report_date: date,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Org-wide attendance status totals for a given date (ADMIN only)."""
    rows = (await db.execute(
        select(AttendanceSession.status, func.count())
        .where(AttendanceSession.attendance_date == report_date)
        .group_by(AttendanceSession.status)
    )).all()
    return {"date": report_date, "totals": {status: count for status, count in rows}}


@router.get("/reports/attendance/monthly")
async def monthly_attendance(
    year: int,
    month: int,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Org-wide attendance status totals for a given month (ADMIN only)."""
    if month not in range(1, 13):
        raise HTTPException(422, "month must be 1–12")
    rows = (await db.execute(
        select(AttendanceSession.status, func.count())
        .where(
            func.extract("year", AttendanceSession.attendance_date) == year,
            func.extract("month", AttendanceSession.attendance_date) == month,
        )
        .group_by(AttendanceSession.status)
    )).all()
    return {"year": year, "month": month, "totals": {status: count for status, count in rows}}


@router.get("/reports/attendance/employee/{employee_id}")
async def employee_attendance_report(
    employee_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Per-employee attendance summary with daily breakdown.
    ADMIN may query any employee; MANAGER only their direct reports.
    """
    target = await db.get(Employee, employee_id)
    if not target:
        raise HTTPException(404, "Employee not found")

    roles = await role_names(user, db)
    if target.user_id != user.id:
        if "ADMIN" not in roles:
            if "MANAGER" in roles:
                viewer_emp = (await db.execute(
                    select(Employee).where(Employee.user_id == user.id)
                )).scalar_one_or_none()
                if viewer_emp:
                    link = (await db.execute(
                        select(EmployeeReporting).where(
                            EmployeeReporting.employee_id == employee_id,
                            EmployeeReporting.manager_employee_id == viewer_emp.id,
                            EmployeeReporting.effective_to.is_(None),
                        )
                    )).scalar_one_or_none()
                    if not link:
                        raise HTTPException(403, "Employee is not in your team")
                else:
                    raise HTTPException(403, "Not allowed")
            else:
                raise HTTPException(403, "Not allowed")

    stmt = select(AttendanceSession).where(AttendanceSession.employee_id == employee_id)
    if start_date:
        stmt = stmt.where(AttendanceSession.attendance_date >= start_date)
    if end_date:
        stmt = stmt.where(AttendanceSession.attendance_date <= end_date)
    rows = (await db.execute(stmt.order_by(AttendanceSession.attendance_date))).scalars().all()

    total_minutes = sum(r.working_minutes or 0 for r in rows)
    present = sum(1 for r in rows if r.status in ("COMPLETED", "REGULARIZED"))
    return {
        "employee_id": employee_id,
        "period": {"start_date": start_date, "end_date": end_date},
        "summary": {
            "total_days": len(rows),
            "present_days": present,
            "total_working_minutes": total_minutes,
        },
        "sessions": [
            {"date": r.attendance_date, "status": r.status, "working_minutes": r.working_minutes}
            for r in rows
        ],
    }


# ── Leave Reports ─────────────────────────────────────────────────────────────

@router.get("/reports/leave/summary")
async def leave_summary(
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Org-wide leave request count and quantity grouped by status (ADMIN only)."""
    rows = (await db.execute(
        select(
            LeaveRequest.status,
            func.count(),
            func.coalesce(func.sum(LeaveRequest.calculated_quantity), 0),
        ).group_by(LeaveRequest.status)
    )).all()
    return [{"status": s, "request_count": n, "quantity": float(q)} for s, n, q in rows]


@router.get("/reports/leave/employee/{employee_id}")
async def employee_leave_report(
    employee_id: int,
    status: str | None = Query(None, pattern="^(PENDING|APPROVED|REJECTED|CANCELLED)$"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Per-employee leave history with optional status filter.
    ADMIN may query any employee; MANAGER only their direct reports.
    """
    target = await db.get(Employee, employee_id)
    if not target:
        raise HTTPException(404, "Employee not found")

    roles = await role_names(user, db)
    if target.user_id != user.id:
        if "ADMIN" not in roles:
            if "MANAGER" in roles:
                viewer_emp = (await db.execute(
                    select(Employee).where(Employee.user_id == user.id)
                )).scalar_one_or_none()
                if viewer_emp:
                    link = (await db.execute(
                        select(EmployeeReporting).where(
                            EmployeeReporting.employee_id == employee_id,
                            EmployeeReporting.manager_employee_id == viewer_emp.id,
                            EmployeeReporting.effective_to.is_(None),
                        )
                    )).scalar_one_or_none()
                    if not link:
                        raise HTTPException(403, "Employee is not in your team")
                else:
                    raise HTTPException(403, "Not allowed")
            else:
                raise HTTPException(403, "Not allowed")

    stmt = select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id
    ).order_by(LeaveRequest.submitted_at.desc())
    if status:
        stmt = stmt.where(LeaveRequest.status == status)
    rows = (await db.execute(stmt)).scalars().all()

    # Include current balances
    balances = (await db.execute(
        select(LeaveBalance).where(LeaveBalance.employee_id == employee_id)
    )).scalars().all()

    return {
        "employee_id": employee_id,
        "leave_requests": [
            {
                "id": x.id,
                "leave_type_id": x.leave_type_id,
                "start_date": x.start_date,
                "end_date": x.end_date,
                "duration_type": x.duration_type,
                "quantity": float(x.calculated_quantity),
                "status": x.status,
                "submitted_at": x.submitted_at,
            }
            for x in rows
        ],
        "balances": [
            {
                "leave_type_id": b.leave_type_id,
                "available": float(b.available_balance or 0),
                "used": float(b.used_balance or 0),
            }
            for b in balances
        ],
    }


# ── Approvals & Audit ─────────────────────────────────────────────────────────

@router.get("/reports/approvals/pending")
async def pending_approvals(
    module_code: str | None = None,
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """List all PENDING approval requests org-wide. Optionally filter by module_code."""
    stmt = select(ApprovalRequest).where(ApprovalRequest.status == "PENDING")
    if module_code:
        stmt = stmt.where(ApprovalRequest.module_code == module_code.upper())
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": x.id,
            "module": x.module_code,
            "reference_id": x.reference_id,
            "requester_id": x.requester_id,
            "created_at": x.created_at,
        }
        for x in rows
    ]


@router.get("/audit-logs")
async def audit_logs(
    action: str | None = None,
    entity_type: str | None = None,
    actor_user_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve recent audit log entries. Supports filtering by action keyword,
    entity type, and actor user. Results are newest-first up to `limit` rows.
    """
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action}%"))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type.upper())
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    stmt = stmt.limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": x.id,
            "actor_user_id": x.actor_user_id if x.actor_user_id else None,
            "action": x.action,
            "entity_type": x.entity_type,
            "entity_id": x.entity_id,
            "before": x.before_json,
            "after": x.after_json,
            "created_at": x.created_at,
        }
        for x in rows
    ]

from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from app.core.config import settings
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.models import User, Employee, LeaveType, LeavePolicy, LeaveBalance, LeaveTransaction, LeaveRequest, Holiday, HolidayCalendar, EmployeeReporting, AuditLog, ApprovalRequest, ApprovalStep
from app.schemas.leave import LeaveCreate, LeaveDecision, OpeningBalanceIn
from app.core.dependencies import current_user, employee_for_user, require_roles, role_names

router = APIRouter(tags=["Leave Management"])
def as_float(v): return float(v or 0)


async def default_holidays(db: AsyncSession, start: date, end: date) -> set[date]:
    calendar = (await db.execute(select(HolidayCalendar).where(HolidayCalendar.is_default.is_(True), HolidayCalendar.is_active.is_(True)))).scalar_one_or_none()
    if not calendar:
        return set()
    rows = (await db.execute(select(Holiday.holiday_date).where(Holiday.holiday_calendar_id == calendar.id, Holiday.is_active.is_(True), Holiday.is_optional.is_(False), Holiday.holiday_date.between(start, end)))).scalars().all()
    return set(rows)


async def update_balance(db: AsyncSession, employee_id: int, leave_type_id: int, transaction_type: str, qty: float, actor: int, effective_date: date, reason: str, ref_type: str | None = None, ref_id: int | None = None):
    """Post a ledger transaction and update the summary atomically; ledger remains authoritative."""
    balance = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == employee_id, LeaveBalance.leave_type_id == leave_type_id).with_for_update())).scalar_one_or_none()
    if not balance:
        balance = LeaveBalance(employee_id=employee_id,
                               leave_type_id=leave_type_id)
        db.add(balance)
        await db.flush()
    signed = qty
    if transaction_type in ("DEDUCTION", "NEGATIVE_ADJUSTMENT"):
        signed = -qty
    balance.available_balance = as_float(balance.available_balance) + signed
    if transaction_type == "OPENING":
        balance.opening_balance = as_float(balance.opening_balance) + qty
    elif transaction_type == "ACCRUAL":
        balance.accrued_balance = as_float(balance.accrued_balance) + qty
    elif transaction_type == "DEDUCTION":
        balance.used_balance = as_float(balance.used_balance) + qty
    elif transaction_type in ("ADJUSTMENT", "REVERSAL", "CARRY_FORWARD"):
        balance.adjusted_balance = as_float(balance.adjusted_balance) + signed
    db.add(LeaveTransaction(employee_id=employee_id, leave_type_id=leave_type_id, transaction_type=transaction_type, quantity=qty,
           effective_date=effective_date, reference_type=ref_type, reference_id=ref_id, reason=reason, created_by=actor))
    return balance


@router.post("/leaves")
async def apply_leave(data: LeaveCreate, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Create pending full-day/hourly request. No leave deduction occurs until approval."""
    employee = await employee_for_user(user, db)
    leave_type = await db.get(LeaveType, data.leaveTypeId)
    if not leave_type or not leave_type.is_active:
        raise HTTPException(404, "Active leave type not found")
    policy_result = await db.execute(select(LeavePolicy).where(LeavePolicy.leave_type_id == leave_type.id, LeavePolicy.is_active.is_(True), LeavePolicy.effective_from <= data.startDate, (LeavePolicy.effective_to.is_(None) | (LeavePolicy.effective_to >= data.startDate))))
    policy = policy_result.scalar_one_or_none()
    if not policy:
        raise HTTPException(
            422, "No active common leave policy for selected date")
    if data.durationType == "HOURLY":
        if leave_type.unit_type != "HOUR":
            raise HTTPException(
                422, "This leave type does not support hourly requests")
        if data.startTime < datetime.strptime("09:00", "%H:%M").time() or data.endTime > datetime.strptime("18:00", "%H:%M").time():
            raise HTTPException(
                422, "Hourly leave must fall within configured working hours (09:00–18:00 baseline)")
        quantity = (datetime.combine(data.startDate, data.endTime) -
                    datetime.combine(data.startDate, data.startTime)).total_seconds() / 3600
        if quantity <= 0:
            raise HTTPException(422, "Leave duration must be positive")
    else:
        if leave_type.unit_type != "DAY":
            raise HTTPException(
                422, "This leave type is hour-based; submit an hourly request")
        holidays = await default_holidays(db, data.startDate, data.endDate)
        quantity = sum(1 for i in range((data.endDate-data.startDate).days+1) if (data.startDate +
                       timedelta(days=i)).weekday() < 5 and (data.startDate+timedelta(days=i)) not in holidays)
        if quantity <= 0:
            raise HTTPException(
                422, "Selected period contains no eligible working days")
    overlapping_rows = (await db.execute(select(LeaveRequest).where(LeaveRequest.employee_id == employee.id, LeaveRequest.status.in_(["PENDING", "APPROVED"]), LeaveRequest.start_date <= data.endDate, LeaveRequest.end_date >= data.startDate))).scalars().all()
    for existing in overlapping_rows:
        # Hourly requests may share a date only when their time intervals do not overlap.
        if data.durationType == "HOURLY" and existing.duration_type == "HOURLY" and existing.start_date == data.startDate:
            if data.startTime < existing.end_time and data.endTime > existing.start_time:
                raise HTTPException(
                    409, "Hourly leave overlaps an existing request")
        else:
            raise HTTPException(
                409, "Leave request overlaps an existing pending or approved request")
    balance = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == employee.id, LeaveBalance.leave_type_id == leave_type.id))).scalar_one_or_none()
    if not balance or as_float(balance.available_balance) < quantity:
        raise HTTPException(422, "Insufficient leave balance")
    req = LeaveRequest(employee_id=employee.id, leave_type_id=leave_type.id, duration_type=data.durationType, start_date=data.startDate, end_date=data.endDate,
                       start_time=data.startTime, end_time=data.endTime, requested_quantity=quantity, calculated_quantity=quantity, reason=data.reason)
    db.add(req)
    await db.flush()
    reporting_result = await db.execute(select(EmployeeReporting).where(EmployeeReporting.employee_id == employee.id, EmployeeReporting.is_primary.is_(True), EmployeeReporting.effective_from <= data.startDate, (EmployeeReporting.effective_to.is_(None) | (EmployeeReporting.effective_to >= data.startDate))))
    reporting = reporting_result.scalar_one_or_none()
    if not reporting:
        raise HTTPException(422, "No effective reporting manager configured")
    approval = ApprovalRequest(
        module_code="LEAVE", reference_id=req.id, requester_id=user.id)
    db.add(approval)
    await db.flush()
    db.add(ApprovalStep(approval_request_id=approval.id, step_number=1,
           approver_employee_id=reporting.manager_employee_id))
    db.add(AuditLog(actor_user_id=user.id, action="LEAVE_APPLIED",
           entity_type="LEAVE_REQUEST", entity_id=str(req.id)))
    await db.commit()
    return {"id": req.id, "status": req.status, "calculated_quantity": quantity}


@router.get("/leaves/mine")
async def my_leaves(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db)
    rows = (await db.execute(select(LeaveRequest).where(LeaveRequest.employee_id == employee.id).order_by(LeaveRequest.submitted_at.desc()))).scalars().all()
    return [{"id": x.id, "leave_type_id": x.leave_type_id, "start_date": x.start_date, "end_date": x.end_date, "duration_type": x.duration_type, "quantity": as_float(x.calculated_quantity), "status": x.status} for x in rows]


@router.get("/leaves/{leave_id}")
async def leave_detail(leave_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    req = await db.get(LeaveRequest, leave_id)
    if not req:
        raise HTTPException(404, "Leave request not found")
    roles = await role_names(user, db)
    employee = await employee_for_user(user, db)
    if req.employee_id != employee.id and not roles.intersection({"ADMIN", "MANAGER"}):
        raise HTTPException(403, "Not allowed")
    return {"id": req.id, "employee_id": req.employee_id, "leave_type_id": req.leave_type_id, "start_date": req.start_date, "end_date": req.end_date, "duration_type": req.duration_type, "quantity": as_float(req.calculated_quantity), "reason": req.reason, "status": req.status}


@router.get("/leaves/pending-approval")
async def pending_leaves(user: User = Depends(require_roles("MANAGER")), db: AsyncSession = Depends(get_db)):
    manager = await employee_for_user(user, db)
    rows = (await db.execute(select(LeaveRequest).join(EmployeeReporting, EmployeeReporting.employee_id == LeaveRequest.employee_id).where(EmployeeReporting.manager_employee_id == manager.id, EmployeeReporting.effective_to.is_(None), LeaveRequest.status == "PENDING"))).scalars().all()
    return [{"id": x.id, "employee_id": x.employee_id, "start_date": x.start_date, "end_date": x.end_date, "quantity": as_float(x.calculated_quantity), "reason": x.reason} for x in rows]


@router.post("/leaves/{leave_id}/decision")
async def leave_decision(leave_id: int, data: LeaveDecision, user: User = Depends(require_roles("MANAGER")), db: AsyncSession = Depends(get_db)):
    manager = await employee_for_user(user, db)
    req = await db.get(LeaveRequest, leave_id)
    if not req or req.status != "PENDING":
        raise HTTPException(404, "Pending leave request not found")
    reporting = (await db.execute(select(EmployeeReporting).where(EmployeeReporting.employee_id == req.employee_id, EmployeeReporting.manager_employee_id == manager.id, EmployeeReporting.effective_to.is_(None)))).scalar_one_or_none()
    if not reporting:
        raise HTTPException(403, "Request is outside your team")
    req.decided_by = user.id
    if data.decision == "REJECT":
        req.status = "REJECTED"
    else:
        balance = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == req.employee_id, LeaveBalance.leave_type_id == req.leave_type_id).with_for_update())).scalar_one_or_none()
        qty = as_float(req.calculated_quantity)
        if not balance or as_float(balance.available_balance) < qty:
            raise HTTPException(409, "Insufficient balance at approval time")
        req.status = "APPROVED"
        await update_balance(db, req.employee_id, req.leave_type_id, "DEDUCTION", qty, user.id, date.today(), "Approved leave deduction", "LEAVE_REQUEST", req.id)
    db.add(AuditLog(actor_user_id=user.id, action="LEAVE_"+data.decision,
           entity_type="LEAVE_REQUEST", entity_id=str(req.id), after_json={"comments": data.comments}))
    await db.commit()
    return {"id": req.id, "status": req.status}


@router.post("/leaves/{leave_id}/cancel")
async def cancel_leave(leave_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Cancel approved leave only before start date and post one idempotent reversal."""
    employee = await employee_for_user(user, db)
    req = await db.get(LeaveRequest, leave_id)
    if not req or req.employee_id != employee.id:
        raise HTTPException(404, "Leave request not found")
    if req.status != "APPROVED":
        raise HTTPException(409, "Only approved leave can be cancelled")
    if datetime.now(ZoneInfo(settings.organization_timezone)).date() >= req.start_date:
        raise HTTPException(
            409, "Automatic cancellation is allowed only before leave starts")
    reversal = (await db.execute(select(LeaveTransaction).where(LeaveTransaction.reference_type == "LEAVE_CANCEL", LeaveTransaction.reference_id == req.id))).scalar_one_or_none()
    if reversal:
        raise HTTPException(
            409, "Leave cancellation has already been processed")
    req.status = "CANCELLED"
    req.cancelled_at = datetime.now(timezone.utc)
    await update_balance(db, req.employee_id, req.leave_type_id, "REVERSAL", as_float(req.calculated_quantity), user.id, datetime.now(ZoneInfo(settings.organization_timezone)).date(), "Approved leave cancellation reversal", "LEAVE_CANCEL", req.id)
    db.add(AuditLog(actor_user_id=user.id, action="LEAVE_CANCELLED",
           entity_type="LEAVE_REQUEST", entity_id=str(req.id)))
    await db.commit()
    return {"id": req.id, "status": req.status}


@router.get("/leave-balances/mine")
async def my_balances(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db)
    rows = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == employee.id))).scalars().all()
    return [{"leave_type_id": x.leave_type_id, "opening": as_float(x.opening_balance), "accrued": as_float(x.accrued_balance), "used": as_float(x.used_balance), "available": as_float(x.available_balance)} for x in rows]


@router.get("/leave-balances/employees/{employee_id}")
async def employee_balances(employee_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    roles = await role_names(user, db)
    if not roles.intersection({"ADMIN", "MANAGER"}):
        raise HTTPException(403, "Not allowed")
    rows = (await db.execute(select(LeaveBalance).where(LeaveBalance.employee_id == employee_id))).scalars().all()
    return [{"leave_type_id": x.leave_type_id, "available": as_float(x.available_balance)} for x in rows]


@router.post("/leave-balances/{employee_id}/opening-balance")
async def opening_balance(employee_id: int, data: OpeningBalanceIn, user: User = Depends(require_roles("ADMIN")), db: AsyncSession = Depends(get_db)):
    if not await db.get(Employee, employee_id) or not await db.get(LeaveType, data.leaveTypeId):
        raise HTTPException(404, "Employee or leave type not found")
    await update_balance(db, employee_id, data.leaveTypeId, "OPENING", data.quantity, user.id, data.effectiveDate, data.reason)
    db.add(AuditLog(actor_user_id=user.id, action="LEAVE_OPENING_BALANCE_ASSIGNED", entity_type="EMPLOYEE", entity_id=str(
        employee_id), after_json={"leave_type_id": data.leaveTypeId, "quantity": data.quantity, "reason": data.reason}))
    await db.commit()
    return {"success": True, "message": "Opening balance assigned"}


@router.get("/leave-transactions/mine")
async def my_transactions(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db)
    rows = (await db.execute(select(LeaveTransaction).where(LeaveTransaction.employee_id == employee.id).order_by(LeaveTransaction.created_at.desc()))).scalars().all()
    return [{"id": x.id, "leave_type_id": x.leave_type_id, "type": x.transaction_type, "quantity": as_float(x.quantity), "effective_date": x.effective_date, "reason": x.reason} for x in rows]

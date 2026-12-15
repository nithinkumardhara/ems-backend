from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.db.session import get_db
from app.models import User, Employee, AttendanceSession, AttendanceEvent, RegularizationRequest, EmployeeReporting, AuditLog
from app.schemas.attendance import ClockEventIn, RegularizationIn, DecisionIn
from app.core.dependencies import current_user, employee_for_user, require_roles, role_names

router = APIRouter(prefix="/attendance", tags=["Attendance"])
def local_now(): return datetime.now(ZoneInfo(settings.organization_timezone))
async def record_event(kind: str, data: ClockEventIn, user: User, db: AsyncSession):
    employee = await employee_for_user(user, db)
    existing = (await db.execute(select(AttendanceEvent).where(AttendanceEvent.employee_id == employee.id, AttendanceEvent.idempotency_key == data.idempotencyKey))).scalar_one_or_none()
    if existing: return {"attendanceId": existing.session_id, "eventId": existing.id, "status": "RECORDED", "serverTimestamp": existing.event_timestamp}
    if data.accuracyMeters > settings.gps_max_accuracy_meters: raise HTTPException(422, "GPS accuracy is outside the permitted threshold; submit regularization if GPS is unavailable")
    now = datetime.now(timezone.utc); today = local_now().date()
    session = (await db.execute(select(AttendanceSession).where(AttendanceSession.employee_id == employee.id, AttendanceSession.attendance_date == today).with_for_update())).scalar_one_or_none()
    if kind == "CLOCK_IN":
        if session: raise HTTPException(409, "Attendance already exists for today")
        session = AttendanceSession(employee_id=employee.id, attendance_date=today, status="OPEN"); db.add(session); await db.flush()
    else:
        if not session or session.status != "OPEN": raise HTTPException(409, "No open clock-in session; use regularization if required")
    event = AttendanceEvent(employee_id=employee.id, session_id=session.id, event_type=kind, event_timestamp=now, client_timestamp=data.clientTimestamp, latitude=data.latitude, longitude=data.longitude, gps_accuracy_m=data.accuracyMeters, source=data.source, idempotency_key=data.idempotencyKey, recorded_by=user.id)
    db.add(event); await db.flush()
    if kind == "CLOCK_IN": session.clock_in_event_id = event.id
    else:
        session.clock_out_event_id = event.id; session.status = "COMPLETED"
        start = (await db.execute(select(AttendanceEvent).where(AttendanceEvent.id == session.clock_in_event_id))).scalar_one()
        session.working_minutes = max(0, int((now - start.event_timestamp).total_seconds() // 60))
    db.add(AuditLog(actor_user_id=user.id, action=kind, entity_type="ATTENDANCE_SESSION", entity_id=str(session.id)))
    await db.commit()
    return {"attendanceId": session.id, "eventId": event.id, "status": session.status, "serverTimestamp": now}

@router.post("/clock-in")
async def clock_in(data: ClockEventIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Capture a single GPS-validated clock-in using server-local attendance date and idempotency."""
    return await record_event("CLOCK_IN", data, user, db)
@router.post("/clock-out")
async def clock_out(data: ClockEventIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Close the current open attendance session and calculate elapsed minutes."""
    return await record_event("CLOCK_OUT", data, user, db)
@router.get("/today")
async def today(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db)
    row = (await db.execute(select(AttendanceSession).where(AttendanceSession.employee_id == employee.id, AttendanceSession.attendance_date == local_now().date()))).scalar_one_or_none()
    return {"attendance": None if not row else {"id": row.id, "status": row.status, "working_minutes": row.working_minutes}}
@router.get("/history")
async def history(user: User = Depends(current_user), db: AsyncSession = Depends(get_db), start_date: date | None = None, end_date: date | None = None):
    employee = await employee_for_user(user, db); stmt = select(AttendanceSession).where(AttendanceSession.employee_id == employee.id)
    if start_date: stmt = stmt.where(AttendanceSession.attendance_date >= start_date)
    if end_date: stmt = stmt.where(AttendanceSession.attendance_date <= end_date)
    rows = (await db.execute(stmt.order_by(AttendanceSession.attendance_date.desc()))).scalars().all()
    return [{"id": x.id, "date": x.attendance_date, "status": x.status, "working_minutes": x.working_minutes} for x in rows]
@router.get("/team")
async def team_attendance(user: User = Depends(require_roles("MANAGER", "ADMIN")), db: AsyncSession = Depends(get_db), attendance_date: date | None = None):
    manager = await employee_for_user(user, db); roles = await role_names(user, db)
    stmt = select(AttendanceSession).join(Employee, Employee.id == AttendanceSession.employee_id)
    if "ADMIN" not in roles:
        stmt = stmt.join(EmployeeReporting, EmployeeReporting.employee_id == Employee.id).where(EmployeeReporting.manager_employee_id == manager.id, EmployeeReporting.is_primary.is_(True), EmployeeReporting.effective_to.is_(None))
    if attendance_date: stmt = stmt.where(AttendanceSession.attendance_date == attendance_date)
    rows = (await db.execute(stmt)).scalars().all()
    return [{"id": x.id, "employee_id": x.employee_id, "date": x.attendance_date, "status": x.status, "working_minutes": x.working_minutes} for x in rows]

@router.post("/regularizations")
async def submit_regularization(data: RegularizationIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db); today = local_now().date()
    if data.attendanceDate > today or (today - data.attendanceDate).days > settings.regularization_window_days: raise HTTPException(422, "Regularization date is outside the permitted submission window")
    if data.requestedClockOut <= data.requestedClockIn: raise HTTPException(422, "Clock-out must be after clock-in")
    duplicate = (await db.execute(select(RegularizationRequest).where(RegularizationRequest.employee_id == employee.id, RegularizationRequest.attendance_date == data.attendanceDate, RegularizationRequest.status.in_(["PENDING_MANAGER", "PENDING_ADMIN", "APPROVED"])))).scalar_one_or_none()
    if duplicate: raise HTTPException(409, "A conflicting regularization already exists")
    manager = (await db.execute(select(EmployeeReporting).where(EmployeeReporting.employee_id == employee.id, EmployeeReporting.is_primary.is_(True), EmployeeReporting.effective_from <= data.attendanceDate, (EmployeeReporting.effective_to.is_(None) | (EmployeeReporting.effective_to >= data.attendanceDate))))).scalar_one_or_none()
    if not manager: raise HTTPException(422, "No effective reporting manager is configured")
    request = RegularizationRequest(employee_id=employee.id, attendance_date=data.attendanceDate, requested_clock_in=data.requestedClockIn, requested_clock_out=data.requestedClockOut, issue_type=data.issueType, reason=data.reason)
    db.add(request); await db.flush()
    from app.models import ApprovalRequest, ApprovalStep
    approval = ApprovalRequest(module_code="ATTENDANCE_REGULARIZATION", reference_id=request.id, requester_id=user.id); db.add(approval); await db.flush()
    db.add(ApprovalStep(approval_request_id=approval.id, step_number=1, approver_employee_id=manager.manager_employee_id))
    db.add(AuditLog(actor_user_id=user.id, action="REGULARIZATION_SUBMITTED", entity_type="REGULARIZATION", entity_id=str(request.id)))
    await db.commit(); return {"id": request.id, "status": request.status}
@router.get("/regularizations/mine")
async def my_regularizations(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    employee = await employee_for_user(user, db); rows = (await db.execute(select(RegularizationRequest).where(RegularizationRequest.employee_id == employee.id).order_by(RegularizationRequest.submitted_at.desc()))).scalars().all()
    return [{"id": x.id, "date": x.attendance_date, "status": x.status, "reason": x.reason} for x in rows]
@router.get("/regularizations/pending-manager")
async def pending_manager(user: User = Depends(require_roles("MANAGER")), db: AsyncSession = Depends(get_db)):
    manager = await employee_for_user(user, db)
    rows = (await db.execute(select(RegularizationRequest).join(EmployeeReporting, EmployeeReporting.employee_id == RegularizationRequest.employee_id).where(EmployeeReporting.manager_employee_id == manager.id, EmployeeReporting.effective_to.is_(None), RegularizationRequest.status == "PENDING_MANAGER"))).scalars().all()
    return [{"id": x.id, "employee_id": x.employee_id, "date": x.attendance_date, "reason": x.reason} for x in rows]
@router.get("/regularizations/pending-admin")
async def pending_admin(user: User = Depends(require_roles("ADMIN")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(RegularizationRequest).where(RegularizationRequest.status == "PENDING_ADMIN"))).scalars().all()
    return [{"id": x.id, "employee_id": x.employee_id, "date": x.attendance_date, "reason": x.reason} for x in rows]
@router.post("/regularizations/{request_id}/manager-decision")
async def manager_decision(request_id: int, data: DecisionIn, user: User = Depends(require_roles("MANAGER")), db: AsyncSession = Depends(get_db)):
    manager = await employee_for_user(user, db); req = await db.get(RegularizationRequest, request_id)
    if not req or req.status != "PENDING_MANAGER": raise HTTPException(404, "Pending request not found")
    reporting = (await db.execute(select(EmployeeReporting).where(EmployeeReporting.employee_id == req.employee_id, EmployeeReporting.manager_employee_id == manager.id, EmployeeReporting.effective_to.is_(None)))).scalar_one_or_none()
    if not reporting: raise HTTPException(403, "Request is outside your team")
    req.manager_decided_by = user.id; req.status = "PENDING_ADMIN" if data.decision == "APPROVE" else "REJECTED"
    db.add(AuditLog(actor_user_id=user.id, action="REGULARIZATION_MANAGER_"+data.decision, entity_type="REGULARIZATION", entity_id=str(req.id), after_json={"comments": data.comments}))
    await db.commit(); return {"id": req.id, "status": req.status}
@router.post("/regularizations/{request_id}/admin-decision")
async def admin_decision(request_id: int, data: DecisionIn, user: User = Depends(require_roles("ADMIN")), db: AsyncSession = Depends(get_db)):
    req = await db.get(RegularizationRequest, request_id)
    if not req or req.status != "PENDING_ADMIN": raise HTTPException(404, "Pending request not found")
    req.admin_decided_by = user.id; req.final_decided_at = datetime.now(timezone.utc); req.status = "APPROVED" if data.decision == "APPROVE" else "REJECTED"
    if data.decision == "APPROVE":
        session = (await db.execute(select(AttendanceSession).where(AttendanceSession.employee_id == req.employee_id, AttendanceSession.attendance_date == req.attendance_date))).scalar_one_or_none()
        if session: raise HTTPException(409, "Attendance session already exists; manual reconciliation is required")
        session = AttendanceSession(employee_id=req.employee_id, attendance_date=req.attendance_date, status="REGULARIZED"); db.add(session); await db.flush()
        tz = ZoneInfo(settings.organization_timezone)
        for event_type, event_time in (("CLOCK_IN", req.requested_clock_in), ("CLOCK_OUT", req.requested_clock_out)):
            local_dt = datetime.combine(req.attendance_date, event_time, tzinfo=tz)
            event = AttendanceEvent(employee_id=req.employee_id, session_id=session.id, event_type=event_type, event_timestamp=local_dt.astimezone(timezone.utc), latitude=None, longitude=None, gps_accuracy_m=None, source="REGULARIZATION", idempotency_key=f"reg-{req.id}-{event_type.lower()}", recorded_by=user.id)
            db.add(event); await db.flush()
            if event_type == "CLOCK_IN": session.clock_in_event_id = event.id
            else: session.clock_out_event_id = event.id
        session.working_minutes = int((datetime.combine(req.attendance_date, req.requested_clock_out) - datetime.combine(req.attendance_date, req.requested_clock_in)).total_seconds() // 60)
    db.add(AuditLog(actor_user_id=user.id, action="REGULARIZATION_ADMIN_"+data.decision, entity_type="REGULARIZATION", entity_id=str(req.id), after_json={"comments": data.comments}))
    await db.commit(); return {"id": req.id, "status": req.status}

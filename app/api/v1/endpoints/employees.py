"""
Employees module — full CRUD for employee profiles.

Role conventions:
  - POST / PUT / PATCH status: ADMIN only
  - GET list: ADMIN or MANAGER
  - GET detail: own profile (any role) or ADMIN/MANAGER
  - GET /{id}/attendance: ADMIN or MANAGER
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import date

from app.db.session import get_db
from app.models import Employee, User, Role, UserRole, AuditLog, AttendanceSession, EmployeeReporting
from app.schemas.employee import EmployeeCreate, EmployeeUpdate
from app.core.dependencies import current_user, require_roles, role_names
from app.core.security import hash_password

router = APIRouter(prefix="/employees", tags=["Employees"])


# ── Create ────────────────────────────────────────────────────────────────────

@router.post("", status_code=201)
async def create_employee(
    data: EmployeeCreate,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Create an employee profile. If an email is provided a local login is created
    with the supplied temporary_password and the EMPLOYEE role is assigned.
    """
    if data.email:
        existing = (await db.execute(
            select(User).where(User.email == data.email.lower())
        )).scalar_one_or_none()
        if existing:
            raise HTTPException(409, "Email already exists")
        if not data.temporary_password:
            raise HTTPException(422, "temporary_password is required when email is supplied")
        user = User(email=data.email.lower(), password_hash=hash_password(data.temporary_password))
        db.add(user)
        await db.flush()
        role = (await db.execute(
            select(Role).where(Role.name == "EMPLOYEE")
        )).scalar_one_or_none()
        if role:
            db.add(UserRole(user_id=user.id, role_id=role.id))
    else:
        user = None

    # Validate FK references exist
    if data.department_id:
        from app.models import Department
        if not await db.get(Department, data.department_id):
            raise HTTPException(404, "Department not found")
    from app.models import Organization
    default_org = (await db.execute(
        select(Organization)
        .where(Organization.is_active.is_(True))
        .order_by(Organization.id)
        .limit(1)
    )).scalar_one_or_none()

    employee = Employee(
        user_id=user.id if user else None,
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone,
        department_id=data.department_id,
        designation=data.designation,
        organization_unit_id=default_org.id if default_org else None,
        date_of_joining=data.date_of_joining,
    )
    db.add(employee)
    await db.flush()
    db.add(AuditLog(
        actor_user_id=admin.id, action="EMPLOYEE_CREATED",
        entity_type="EMPLOYEE", entity_id=str(employee.id),
        after_json={"first_name": employee.first_name},
    ))
    await db.commit()
    await db.refresh(employee)
    return {
        "id": employee.id,
        "user_id": user.id if user else None,
    }


# ── List ──────────────────────────────────────────────────────────────────────

@router.get("")
async def list_employees(
    q: str | None = None,
    department_id: int | None = None,
    designation: str | None = None,
    employment_status: str | None = Query(None, pattern="^(ACTIVE|INACTIVE|ON_NOTICE|EXITED)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Search the employee directory. Only ADMIN and MANAGER may list all employees.
    Supports free-text search on names and optional filters.
    """
    roles = await role_names(user, db)
    if not roles.intersection({"ADMIN", "MANAGER"}):
        raise HTTPException(403, "Directory access is restricted to ADMIN and MANAGER")

    stmt = select(Employee).options(
        joinedload(Employee.department),
        joinedload(Employee.organization),
    )
    if q:
        stmt = stmt.where(or_(
            Employee.first_name.ilike(f"%{q}%"),
            Employee.last_name.ilike(f"%{q}%"),
        ))
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if designation:
        stmt = stmt.where(Employee.designation == designation)
    if employment_status:
        stmt = stmt.where(Employee.employment_status == employment_status)

    rows = (await db.execute(
        stmt.order_by(Employee.id).offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()

    return {
        "items": [
            {
                "id": x.id,
                "first_name": x.first_name,
                "last_name": x.last_name,
                "phone": x.phone,
                "employment_status": x.employment_status,
                "department_id": x.department_id,
                "department_name": x.department.name if x.department else None,
                "designation": x.designation,
                "organization_unit_id": x.organization_unit_id,
                "organization_name": x.organization.name if x.organization else None,
            }
            for x in rows
        ],
        "page": page,
        "page_size": page_size,
    }


# ── Detail ────────────────────────────────────────────────────────────────────

@router.get("/{employee_id}")
async def get_employee(
    employee_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve full profile of an employee. Any employee may view their own profile.
    ADMIN or MANAGER may view any profile.
    """
    stmt = select(Employee).options(
        joinedload(Employee.department),
        joinedload(Employee.organization),
    ).where(Employee.id == employee_id)
    employee = (await db.execute(stmt)).scalar_one_or_none()
    if not employee:
        raise HTTPException(404, "Employee not found")
    # Allow own profile; require elevated role for others
    if employee.user_id != user.id:
        if not (await role_names(user, db)).intersection({"ADMIN", "MANAGER"}):
            raise HTTPException(403, "Not allowed")
    return {
        "id": employee.id,
        "first_name": employee.first_name,
        "last_name": employee.last_name,
        "phone": employee.phone,
        "department_id": employee.department_id,
        "department_name": employee.department.name if employee.department else None,
        "designation": employee.designation,
        "organization_unit_id": employee.organization_unit_id,
        "organization_name": employee.organization.name if employee.organization else None,
        "date_of_joining": employee.date_of_joining,
        "date_of_exit": employee.date_of_exit,
        "employment_status": employee.employment_status,
        "user_id": employee.user_id,
    }


# ── Update ────────────────────────────────────────────────────────────────────

@router.put("/{employee_id}")
async def update_employee(
    employee_id: int,
    data: EmployeeUpdate,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update mutable fields of an employee profile (name, phone, department, designation)."""
    employee = await db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(404, "Employee not found")

    # Validate FK references if supplied
    updates = data.model_dump(exclude_unset=True)
    if "department_id" in updates and updates["department_id"]:
        from app.models import Department
        if not await db.get(Department, updates["department_id"]):
            raise HTTPException(404, "Department not found")
    before = {k: str(getattr(employee, k)) for k in updates if hasattr(employee, k)}
    for key, value in updates.items():
        setattr(employee, key, value)
    db.add(AuditLog(
        actor_user_id=admin.id, action="EMPLOYEE_UPDATED",
        entity_type="EMPLOYEE", entity_id=str(employee.id),
        before_json=before,
    ))
    await db.commit()
    return {"success": True, "message": "Employee updated"}


# ── Status ────────────────────────────────────────────────────────────────────

@router.patch("/{employee_id}/status")
async def update_status(
    employee_id: int,
    status_value: str = Query(..., alias="status", pattern="^(ACTIVE|INACTIVE|ON_NOTICE|EXITED)$"),
    exit_date: date | None = None,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Change employment status. When status is not ACTIVE the linked user account
    is automatically disabled. Optionally record an exit date when status=EXITED.
    """
    employee = await db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(404, "Employee not found")
    before = employee.employment_status
    employee.employment_status = status_value
    if status_value == "EXITED" and exit_date:
        employee.date_of_exit = exit_date
    if employee.user_id and status_value != "ACTIVE":
        account = await db.get(User, employee.user_id)
        if account:
            account.status = "DISABLED"
    elif employee.user_id and status_value == "ACTIVE":
        account = await db.get(User, employee.user_id)
        if account:
            account.status = "ACTIVE"
    db.add(AuditLog(
        actor_user_id=admin.id, action="EMPLOYEE_STATUS_CHANGED",
        entity_type="EMPLOYEE", entity_id=str(employee.id),
        before_json={"status": before}, after_json={"status": status_value},
    ))
    await db.commit()
    return {"success": True, "status": status_value}


# ── Attendance view (admin/manager) ───────────────────────────────────────────

@router.get("/{employee_id}/attendance")
async def employee_attendance(
    employee_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(31, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve attendance sessions for a specific employee.
    - Any employee may view their own history.
    - ADMIN may view any employee.
    - MANAGER may view employees who currently report to them.
    """
    employee = await db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(404, "Employee not found")

    roles = await role_names(user, db)
    if employee.user_id != user.id:
        if "ADMIN" not in roles:
            if "MANAGER" in roles:
                from app.models import Employee as Emp
                manager_emp = (await db.execute(
                    select(Emp).where(Emp.user_id == user.id)
                )).scalar_one_or_none()
                if manager_emp:
                    is_subordinate = (await db.execute(
                        select(EmployeeReporting).where(
                            EmployeeReporting.employee_id == employee_id,
                            EmployeeReporting.manager_employee_id == manager_emp.id,
                            EmployeeReporting.effective_to.is_(None),
                        )
                    )).scalar_one_or_none()
                    if not is_subordinate:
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
    stmt = stmt.order_by(AttendanceSession.attendance_date.desc()).offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "employee_id": employee_id,
        "items": [
            {
                "id": x.id,
                "date": x.attendance_date,
                "status": x.status,
                "working_minutes": x.working_minutes,
            }
            for x in rows
        ],
        "page": page,
        "page_size": page_size,
    }


# ── Reporting Manager ─────────────────────────────────────────────────────────
# NOTE: Reporting manager GET + PUT are defined in organization.py router
# to colocate all org-hierarchy logic. No duplicate needed here.

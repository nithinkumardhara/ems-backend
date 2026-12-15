"""
Organization module — department management, a read-only organization profile,
and reporting manager management.

Role conventions:
  - GET  endpoints: any authenticated user (current_user)
  - Mutating endpoints: ADMIN only (require_roles("ADMIN"))
  - Reporting-manager PUT: ADMIN only
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import date
from app.db.session import get_db
from app.models import (
    Department, Organization,
    Employee, EmployeeReporting, AuditLog, User,
)
from app.core.dependencies import current_user, require_roles

router = APIRouter(tags=["Organization"])


# ── Pydantic Schemas ──────────────────────────────────────────────────────────

class DepartmentIn(BaseModel):
    name: str
    is_active: bool = True


class ReportingManagerIn(BaseModel):
    manager_employee_id: int
    effective_from: date


# ── Department Endpoints ──────────────────────────────────────────────────────

@router.post("/departments", status_code=201)
async def create_department(
    data: DepartmentIn,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Create a new department."""
    row = Department(name=data.name, is_active=data.is_active)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    db.add(AuditLog(
        actor_user_id=admin.id, action="DEPARTMENT_CREATED",
        entity_type="DEPARTMENT", entity_id=str(row.id),
        after_json={"name": row.name},
    ))
    await db.commit()
    return {"id": row.id, "name": row.name, "is_active": row.is_active}


@router.get("/departments")
async def list_departments(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all active departments ordered by name."""
    rows = (await db.execute(
        select(Department).where(Department.is_active.is_(
            True)).order_by(Department.name)
    )).scalars().all()
    return [{"id": x.id, "name": x.name} for x in rows]


@router.get("/departments/{department_id}")
async def get_department(
    department_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a single department by ID (active or inactive)."""
    row = await db.get(Department, department_id)
    if not row:
        raise HTTPException(404, "Department not found")
    return {"id": row.id, "name": row.name, "is_active": row.is_active}


@router.put("/departments/{department_id}")
async def update_department(
    department_id: int,
    data: DepartmentIn,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Update department name or active status."""
    row = await db.get(Department, department_id)
    if not row:
        raise HTTPException(404, "Department not found")
    before = {"name": row.name, "is_active": row.is_active}
    row.name = data.name
    row.is_active = data.is_active
    db.add(AuditLog(
        actor_user_id=admin.id, action="DEPARTMENT_UPDATED",
        entity_type="DEPARTMENT", entity_id=str(row.id),
        before_json=before, after_json={"name": row.name, "is_active": row.is_active},
    ))
    await db.commit()
    return {"success": True, "id": row.id, "name": row.name}


@router.delete("/departments/{department_id}")
async def deactivate_department(
    department_id: int,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a department by setting is_active=False. Employees retain their FK reference."""
    row = await db.get(Department, department_id)
    if not row:
        raise HTTPException(404, "Department not found")
    if not row.is_active:
        raise HTTPException(409, "Department is already inactive")
    row.is_active = False
    db.add(AuditLog(
        actor_user_id=admin.id, action="DEPARTMENT_DEACTIVATED",
        entity_type="DEPARTMENT", entity_id=str(row.id),
    ))
    await db.commit()
    return {"success": True, "message": "Department deactivated"}


# ── Organization Profile (Read Only) ─────────────────────────────────────────

@router.get("/organization")
async def get_organization_profile(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the seeded single-organization profile."""
    row = (await db.execute(
        select(Organization).where(Organization.is_active.is_(True)).order_by(Organization.id).limit(1)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Default organization record not found")
    return {"id": row.id, "name": row.name, "is_active": row.is_active}

# ── Reporting Manager Endpoint ────────────────────────────────────────────────

@router.get("/employees/{employee_id}/reporting-manager")
async def get_reporting_manager(
    employee_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current active primary reporting manager for an employee."""
    employee = await db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(404, "Employee not found")
    reporting = (await db.execute(
        select(EmployeeReporting).where(
            EmployeeReporting.employee_id == employee_id,
            EmployeeReporting.is_primary.is_(True),
            EmployeeReporting.effective_to.is_(None),
        )
    )).scalar_one_or_none()
    if not reporting:
        return {"employee_id": employee_id, "reporting_manager": None}
    manager = await db.get(Employee, reporting.manager_employee_id)
    return {
        "employee_id": employee_id,
        "reporting_manager": {
            "employee_id": reporting.manager_employee_id,
            "first_name": manager.first_name if manager else None,
            "last_name": manager.last_name if manager else None,
            "effective_from": reporting.effective_from,
        },
    }


@router.put("/employees/{employee_id}/reporting-manager")
async def set_reporting_manager(
    employee_id: int,
    data: ReportingManagerIn,
    admin: User = Depends(require_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """
    Assign or change the primary reporting manager for an employee.
    Closes any currently open primary reporting relationship before inserting a new one.
    """
    if employee_id == data.manager_employee_id:
        raise HTTPException(422, "Employee cannot report to themselves")
    employee = await db.get(Employee, employee_id)
    manager = await db.get(Employee, data.manager_employee_id)
    if not employee or not manager:
        raise HTTPException(404, "Employee or manager not found")
    # Close all current open primary relationships
    active = (await db.execute(
        select(EmployeeReporting).where(
            EmployeeReporting.employee_id == employee_id,
            EmployeeReporting.is_primary.is_(True),
            EmployeeReporting.effective_to.is_(None),
        )
    )).scalars().all()
    for old in active:
        old.effective_to = data.effective_from
    db.add(EmployeeReporting(
        employee_id=employee_id,
        manager_employee_id=data.manager_employee_id,
        is_primary=True,
        effective_from=data.effective_from,
    ))
    db.add(AuditLog(
        actor_user_id=admin.id, action="REPORTING_MANAGER_CHANGED",
        entity_type="EMPLOYEE", entity_id=str(employee_id),
        after_json={"manager_employee_id": str(
            data.manager_employee_id), "effective_from": str(data.effective_from)},
    ))
    await db.commit()
    return {"success": True, "message": "Reporting manager updated"}

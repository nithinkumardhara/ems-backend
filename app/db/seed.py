import asyncio
import sys
from sqlalchemy import func, select, update
from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models import Role, Permission, RolePermission, User, UserRole, HolidayCalendar, Organization
from app.core.security import hash_password

ROLE_NAMES = ("EMPLOYEE", "MANAGER", "ADMIN")
PERMISSIONS = ["ATTENDANCE_CLOCK_IN", "ATTENDANCE_CLOCK_OUT", "ATTENDANCE_VIEW_OWN", "ATTENDANCE_VIEW_TEAM", "LEAVE_APPLY", "LEAVE_VIEW_OWN", "LEAVE_APPROVE", "REGULARIZATION_MANAGER_REVIEW",
               "REGULARIZATION_ADMIN_DECIDE", "EMPLOYEE_CREATE", "EMPLOYEE_UPDATE", "EMPLOYEE_DEACTIVATE", "LEAVE_BALANCE_OPENING_ADJUST", "HOLIDAY_MANAGE", "POLICY_MANAGE", "AUDIT_VIEW"]

async def reset_bootstrap_admin_password():
    """Explicitly reset the configured bootstrap user's password."""
    email = settings.bootstrap_admin_email.strip().lower()
    password = settings.bootstrap_admin_password
    if not email or not password:
        raise ValueError("BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD must be configured")

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(User)
            .where(func.lower(User.email) == email)
            .values(password_hash=hash_password(password))
        )
        if result.rowcount != 1:
            await db.rollback()
            raise ValueError("Expected exactly one bootstrap admin account to update")
        await db.commit()


async def seed(admin_email: str | None = None, admin_password: str | None = None):
    async with AsyncSessionLocal() as db:
        roles = {}
        for name in ROLE_NAMES:
            role = (await db.execute(select(Role).where(Role.name == name))).scalar_one_or_none()
            if not role:
                role = Role(name=name)
                db.add(role)
                await db.flush()
            roles[name] = role
        perms = {}
        for name in PERMISSIONS:
            permission = (await db.execute(select(Permission).where(Permission.name == name))).scalar_one_or_none()
            if not permission:
                permission = Permission(
                    name=name, description=name.replace("_", " ").title())
                db.add(permission)
                await db.flush()
            perms[name] = permission
        role_map = {
            "EMPLOYEE": PERMISSIONS[:6], "MANAGER": PERMISSIONS[:8], "ADMIN": PERMISSIONS}
        for role_name, permission_names in role_map.items():
            for permission_name in permission_names:
                exists = await db.get(RolePermission, (roles[role_name].id, perms[permission_name].id))
                if not exists:
                    db.add(RolePermission(
                        role_id=roles[role_name].id, permission_id=perms[permission_name].id))
        calendar = (await db.execute(select(HolidayCalendar).where(HolidayCalendar.is_default.is_(True)))).scalar_one_or_none()
        if not calendar:
            db.add(HolidayCalendar(name="Organization Calendar",
                   timezone="Asia/Kolkata", is_default=True))
        org = (await db.execute(select(Organization))).scalars().first()
        if not org:
            db.add(Organization(name="VAJRAIOT PVT LTD", is_active=True))
        elif not org.is_active:
            org.is_active = True
        if admin_email and admin_password:
            user = (await db.execute(select(User).where(User.email == admin_email.lower()))).scalar_one_or_none()
            if not user:
                user = User(email=admin_email.lower(),
                            password_hash=hash_password(admin_password))
                db.add(user)
                await db.flush()
                db.add(UserRole(user_id=user.id, role_id=roles["ADMIN"].id))
            else:
                admin_assignment = await db.get(UserRole, (user.id, roles["ADMIN"].id))
                if not admin_assignment:
                    db.add(UserRole(user_id=user.id,
                           role_id=roles["ADMIN"].id))
        await db.commit()
if __name__ == "__main__":
    if "--reset-bootstrap-admin-password" in sys.argv[1:]:
        asyncio.run(reset_bootstrap_admin_password())
    else:
        asyncio.run(seed(
            settings.bootstrap_admin_email or None,
            settings.bootstrap_admin_password or None,
        ))

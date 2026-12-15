from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.core.security import decode_token
from app.models import User, UserRole, Role, Employee

bearer = HTTPBearer(auto_error=True)
async def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer), db: AsyncSession = Depends(get_db)) -> User:
    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "access": raise ValueError()
        user_id = int(payload["sub"])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    user = await db.get(User, user_id)
    if not user or user.status != "ACTIVE": raise HTTPException(status_code=401, detail="User is inactive or unavailable")
    return user

async def role_names(user: User, db: AsyncSession) -> set[str]:
    result = await db.execute(select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id))
    return set(result.scalars().all())

def require_roles(*allowed: str):
    async def checker(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> User:
        if not (await role_names(user, db)).intersection(allowed):
            raise HTTPException(status_code=403, detail="Insufficient role permissions")
        return user
    return checker

async def employee_for_user(user: User, db: AsyncSession) -> Employee:
    result = await db.execute(select(Employee).where(Employee.user_id == user.id))
    employee = result.scalar_one_or_none()
    if not employee: raise HTTPException(status_code=404, detail="Employee profile not found")
    return employee

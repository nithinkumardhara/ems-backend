from fastapi import APIRouter
from app.api.v1.endpoints import auth, employees, organization, attendance, leaves, admin, reports
api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(employees.router)
api_router.include_router(organization.router)
api_router.include_router(attendance.router)
api_router.include_router(leaves.router)
api_router.include_router(admin.router)
api_router.include_router(reports.router)
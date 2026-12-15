from datetime import date
from pydantic import BaseModel, EmailStr, Field
from app.schemas.common import ORMModel
class EmployeeCreate(BaseModel):
    first_name: str
    last_name: str = ""
    email: EmailStr | None = None
    temporary_password: str | None = Field(default=None, min_length=8)
    phone: str | None = None
    department_id: int | None = None
    designation: str | None = None
    date_of_joining: date

class EmployeeUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    department_id: int | None = None
    designation: str | None = None
class EmployeeOut(ORMModel):
    id: int
    first_name: str
    last_name: str
    phone: str | None = None
    date_of_joining: date
    employment_status: str
    department_id: int | None = None
    department_name: str | None = None
    designation: str | None = None
    organization_unit_id: int | None = None
    organization_name: str | None = None

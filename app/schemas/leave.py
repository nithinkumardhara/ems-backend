from datetime import date, time
from pydantic import BaseModel, Field, model_validator
class LeaveCreate(BaseModel):
    leaveTypeId: int
    durationType: str = Field(pattern="^(FULL_DAY|HOURLY)$")
    startDate: date
    endDate: date
    startTime: time | None = None
    endTime: time | None = None
    reason: str = Field(min_length=5, max_length=2000)
    @model_validator(mode="after")
    def validate_range(self):
        if self.endDate < self.startDate: raise ValueError("endDate must be on or after startDate")
        if self.durationType == "HOURLY":
            if self.startDate != self.endDate or not self.startTime or not self.endTime or self.endTime <= self.startTime:
                raise ValueError("Hourly leave requires one date and endTime after startTime")
        return self
class LeaveDecision(BaseModel):
    decision: str = Field(pattern="^(APPROVE|REJECT)$")
    comments: str | None = None
class OpeningBalanceIn(BaseModel):
    leaveTypeId: int
    quantity: float = Field(ge=0)
    effectiveDate: date
    reason: str = Field(min_length=5, max_length=1000)
class LeaveTypeIn(BaseModel):
    name: str
    unit_type: str = Field(pattern="^(DAY|HOUR)$")
    is_paid: bool = True
class LeavePolicyIn(BaseModel):
    leave_type_id: int
    accrual_frequency: str = Field(pattern="^(MONTHLY|YEARLY|NONE)$")
    accrual_amount: float = Field(ge=0)
    effective_from: date
    effective_to: date | None = None
    max_balance: float | None = Field(default=None, ge=0)
    carry_forward_allowed: bool = False
    carry_forward_limit: float | None = Field(default=None, ge=0)
    working_hours_per_day: float = Field(default=8, gt=0, le=24)

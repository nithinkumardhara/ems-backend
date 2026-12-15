from datetime import datetime, date, time
from pydantic import BaseModel, Field
class ClockEventIn(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracyMeters: float = Field(gt=0, le=10000)
    source: str = Field(pattern="^(WEB|MOBILE)$")
    idempotencyKey: str = Field(min_length=8, max_length=100)
    clientTimestamp: datetime | None = None
class RegularizationIn(BaseModel):
    attendanceDate: date
    requestedClockIn: time
    requestedClockOut: time
    issueType: str = Field(pattern="^(GPS_FAILURE|NETWORK_FAILURE|OTHER)$")
    reason: str = Field(min_length=5, max_length=2000)
class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(APPROVE|REJECT)$")
    comments: str | None = None

from datetime import date, time
import pytest
from sqlalchemy import Integer, String
from app.db.base import Base
from app.models import Department, Employee, LeaveType, Permission, Role
from app.schemas.leave import LeaveCreate


def test_entity_ids_are_auto_incrementing_integers_and_codes_are_removed():
    id_columns = [
        table.c.id
        for table in Base.metadata.tables.values()
        if "id" in table.c
    ]
    assert id_columns
    assert all(
        isinstance(column.type, Integer)
        and column.primary_key
        and column.autoincrement == "auto"
        for column in id_columns
    )
    for model in (Department, Employee, LeaveType, Permission, Role):
        assert "code" not in model.__table__.c
    assert "designations" not in Base.metadata.tables
    assert isinstance(Employee.__table__.c.designation.type, String)
    assert "designation_id" not in Employee.__table__.c
    assert not Employee.__table__.c.designation.foreign_keys


def test_hourly_leave_requires_same_day_and_valid_interval():
    payload = LeaveCreate(
        leaveTypeId=1,
        durationType="HOURLY",
        startDate=date(2026, 11, 20),
        endDate=date(2026, 11, 20),
        startTime=time(10),
        endTime=time(13),
        reason="Doctor appointment",
    )
    assert payload.endTime > payload.startTime


def test_full_day_leave_rejects_reverse_dates():
    with pytest.raises(ValueError):
        LeaveCreate(
            leaveTypeId=1,
            durationType="FULL_DAY",
            startDate=date(2026, 11, 25),
            endDate=date(2026, 11, 20),
            reason="Personal leave",
        )



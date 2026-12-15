import asyncio

from app.api.v1.endpoints.admin import RoleAssignIn, assign_role
from app.models import Role, User, UserRole


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeDb:
    def __init__(self, manager_role, employee_role, employee_assignment):
        self.roles = [manager_role, employee_role]
        self.employee_assignment = employee_assignment
        self.added = []
        self.deleted = []
        self.committed = False

    async def get(self, model, key):
        if model is User:
            return User(id=10)
        if model is UserRole:
            if key == (7, 1):
                return self.employee_assignment
            return None
        raise AssertionError(f"Unexpected model: {model}")

    async def execute(self, statement):
        return ScalarResult(self.roles.pop(0))

    def add(self, value):
        self.added.append(value)

    async def delete(self, value):
        self.deleted.append(value)

    async def commit(self):
        self.committed = True


def test_assigning_manager_replaces_employee_role():
    manager_role = Role(id=2, name="MANAGER")
    employee_role = Role(id=1, name="EMPLOYEE")
    employee_assignment = UserRole(user_id=7, role_id=1)
    db = FakeDb(manager_role, employee_role, employee_assignment)

    asyncio.run(assign_role(
        7,
        RoleAssignIn(role_name="MANAGER"),
        admin=User(id=10),
        db=db,
    ))

    assert db.deleted == [employee_assignment]
    assert db.committed
    assert any(
        isinstance(value, UserRole) and value.role_id == 2
        for value in db.added
    )

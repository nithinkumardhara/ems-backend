from datetime import datetime
from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict
T = TypeVar("T")
class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str
    data: T | None = None
    timestamp: datetime
    statusCode: int = 200
    error: str | None = None
class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

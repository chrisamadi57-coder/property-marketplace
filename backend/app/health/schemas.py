from typing import Literal

from pydantic import BaseModel

Status = Literal["ok", "unavailable"]


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class DependencyStatus(BaseModel):
    database: Status
    redis: Status


class ReadinessResponse(BaseModel):
    status: Status
    checks: DependencyStatus

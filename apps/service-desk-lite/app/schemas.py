from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Priority = Literal["low", "normal", "high"]
TicketStatus = Literal["open", "in_progress", "closed"]
ServiceStatus = Literal["operational", "degraded", "outage"]


class TicketIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    requester: str = Field(min_length=1, max_length=100)
    priority: Priority = "normal"


class TicketUpdate(BaseModel):
    status: TicketStatus


class TicketOut(TicketIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: TicketStatus
    created_at: datetime


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    status: ServiceStatus
    updated_at: datetime


class ServiceUpdate(BaseModel):
    status: ServiceStatus


class BannerIO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message: str = Field(default="", max_length=500)
    active: bool = False

"""Output model. schema/change_order.schema.json is the published contract for this shape."""
from __future__ import annotations

from datetime import date
from typing import Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

FIELDS = (
    "project_name",
    "contract_number",
    "change_order_number",
    "date",
    "requested_by",
    "description",
    "amount",
    "schedule_impact_days",
    "approval_status",
)

ApprovalStatus = Literal["approved", "pending", "rejected"]


class Extracted(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")

    value: Optional[T] = None
    confidence: float = Field(ge=0.0, le=1.0)


class ChangeOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_name: Extracted[str]
    contract_number: Extracted[str]
    change_order_number: Extracted[str]
    date: Extracted[date]
    requested_by: Extracted[str]
    description: Extracted[str]
    amount: Extracted[float]
    schedule_impact_days: Extracted[int]
    approval_status: Extracted[ApprovalStatus]
    needs_review: bool
    review_reasons: list[str] = Field(default_factory=list)

"""Shape of the LLM's reply, checked with Pydantic before anything uses it (the Zod step).

A reply that does not fit is sent back to the model once with the validation errors. Checks here are
about shape only: whether a chosen ID was offered, or a quote is in the document, is the pipeline's job.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

__all__ = ["Answer", "Answers", "ValidationError", "errors_for_model"]


def _to_str(v: Any) -> Any:
    return str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


class Answer(BaseModel):
    """One field. Either `choice` (a candidate ID, or "NONE") or `value` with a verbatim `evidence` quote."""

    model_config = ConfigDict(extra="ignore")

    choice: Optional[str] = None
    value: Any = None
    evidence: Optional[str] = None
    source: Literal["text", "image"] = "text"
    confidence: float = Field(ge=0, le=1)

    _str = field_validator("choice", "evidence", mode="before")(_to_str)


class Answers(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fields: dict[str, Answer]


def errors_for_model(e: ValidationError, limit: int = 8) -> str:
    """Short error list to send back to the model, e.g. 'fields.amount.confidence: ...'."""
    lines = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()[:limit]]
    return "\n".join(lines)

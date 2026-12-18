"""GST Validation schemas."""

from typing import Optional
from pydantic import BaseModel, Field


class ValidationIssue(BaseModel):
    rule_id: str
    category: str
    field_name: str
    severity: str = Field(pattern="^(Critical|Warning|Information|Passed)$")
    passed: bool
    actual_value: Optional[str] = None
    expected_value: Optional[str] = None
    message: str
    suggested_correction: Optional[str] = None


class ValidationReport(BaseModel):
    results: list[ValidationIssue] = Field(default_factory=list)
    critical_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    passed_count: int = 0
    requires_human_review: bool = False
    summary: str = ""

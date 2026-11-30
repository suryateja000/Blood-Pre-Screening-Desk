"""Pydantic schemas for FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class LiveKitTokenRequest(BaseModel):
    component: str = Field(default="WHOLE_BLOOD")
    language: str = Field(default="English")
    donor_id: Optional[str] = None
    donor_name: Optional[str] = None


class ScreeningStepRequest(BaseModel):
    screening_id: Optional[str] = None
    component: str = Field(default="WHOLE_BLOOD")
    language: str = Field(default="English")
    donor_id: Optional[str] = None
    donor_name: Optional[str] = None
    answers: Dict[str, Any] = Field(default_factory=dict)


class ScreeningFlagRequest(BaseModel):
    screening_id: Optional[str] = None
    component: str = Field(default="WHOLE_BLOOD")
    language: str = Field(default="English")
    donor_id: Optional[str] = None
    donor_name: Optional[str] = None
    reason: str = Field(default="Voice input unclear twice; flagged for human coordinator")
    answers: Dict[str, Any] = Field(default_factory=dict)


class UnmaskPhoneRequest(BaseModel):
    actor: str = Field(default="Desk Coordinator")
    donor_confirmed: bool = Field(default=True)
    reason: str = Field(default="On-site donor verification")

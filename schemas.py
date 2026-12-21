"""Typed data model: slots with provenance, rule results, case file, audit events."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Pathway(str, Enum):
    REQUIRED = "REQUIRED"
    NOT_REQUIRED = "NOT_REQUIRED"
    CONDITIONAL = "CONDITIONAL"
    UNRESOLVED = "UNRESOLVED"
    PENDING = "PENDING"


class Status(str, Enum):
    APPLICABLE = "APPLICABLE"
    CONDITIONAL = "CONDITIONAL"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNRESOLVED = "UNRESOLVED"
    MET = "MET"
    NOT_MET = "NOT_MET"


class SlotValue(BaseModel):
    name: str
    value: Any
    source: Literal["speech", "text", "document", "profile", "system"]
    evidence: str = ""              # utterance text span, or document field reference
    evidence_id: str = ""           # utterance id or document id
    confidence: float = 1.0
    confirmed: bool = True
    at: str = Field(default_factory=now)


class Conflict(BaseModel):
    slot: str
    values: list[SlotValue]
    resolved: bool = False
    resolution: str = ""


class PathwayResult(BaseModel):
    outcome: Pathway
    rule_id: Optional[str] = None
    explanation: str = ""
    sources: list[str] = []
    ask: list[str] = []                         # slots to ask next
    branches: list[dict] = []                   # for CONDITIONAL: assumption -> outcome
    unclear: list[str] = []


class RequirementResult(BaseModel):
    id: str
    title: str
    status: Status
    note: str = ""
    sources: list[str] = []


class DocumentItem(BaseModel):
    id: str
    title: str
    status: Literal["HAVE", "MISSING", "UNKNOWN"]
    sources: list[str] = []
    alternatives: str = ""
    note: str = ""


class Turn(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    lang: str = "hi"
    asr_confidence: Optional[float] = None
    at: str = Field(default_factory=now)


class AuditEvent(BaseModel):
    session_id: str
    type: str
    data: dict
    at: str = Field(default_factory=now)


class CaseFile(BaseModel):
    session_id: str
    generated_at: str = Field(default_factory=now)
    journey: str
    rules_version: str
    business: dict
    facts: list[SlotValue]
    pathway: PathwayResult
    pathway_history: list[dict]
    requirements: list[RequirementResult]
    composition_checks: list[RequirementResult]
    documents: list[DocumentItem]
    ready_to_apply: bool
    blockers: list[str]
    conflicts: list[Conflict]
    open_questions: list[str]
    escalation: Optional[dict] = None
    mock_application: Optional[dict] = None
    next_action: str
    sources: dict
    limitations: list[str]
    disclaimer: str

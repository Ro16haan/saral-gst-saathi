"""Append-only JSONL audit log per session, with replay."""
from __future__ import annotations

import json
from pathlib import Path

from .schemas import AuditEvent

AUDIT_DIR = Path(__file__).resolve().parent.parent / "data" / "audit"


class AuditLog:
    def __init__(self, session_id: str, directory: Path = AUDIT_DIR):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{session_id}.jsonl"
        self.session_id = session_id
        self.events: list[AuditEvent] = []

    def log(self, type_: str, **data) -> None:
        ev = AuditEvent(session_id=self.session_id, type=type_, data=data)
        self.events.append(ev)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(ev.model_dump_json() + "\n")


def replay(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine import RuleSet  # noqa: E402
from app.dialogue import Session  # noqa: E402


@pytest.fixture(scope="session")
def rules():
    return RuleSet()


@pytest.fixture
def chat(rules, tmp_path, monkeypatch):
    import app.audit as audit
    monkeypatch.setattr(audit, "AUDIT_DIR", tmp_path)

    def _run(turns, profile=None):
        s = Session(rules, profile=profile)
        s.greet()
        replies = []
        for turn in turns:
            if isinstance(turn, dict):
                replies.append(s.ingest_document(turn["doc"], turn["fields"]))
            elif isinstance(turn, tuple):
                replies.append(s.handle(turn[0], asr_confidence=turn[1]))
            else:
                replies.append(s.handle(turn))
        return s, replies
    return _run

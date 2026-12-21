"""FastAPI service. Run: uvicorn app.api:app --reload"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from .audit import replay
from .dialogue import Session
from .engine import RuleSet
from .outputs import build_casefile, render_html

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="GST Registration Navigator", version="0.1.0")
RULES = RuleSet()
SESSIONS: dict[str, Session] = {}


class StartReq(BaseModel):
    profile: Optional[str] = None      # name of a file in data/profiles, without .json
    lang: str = "hi"


class TurnReq(BaseModel):
    text: str
    asr_confidence: Optional[float] = None
    lang: Optional[str] = None


class DocReq(BaseModel):
    doc_type: str
    fields: dict


def _get(sid: str) -> Session:
    if sid not in SESSIONS:
        raise HTTPException(404, "Unknown session")
    return SESSIONS[sid]


@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/profiles")
def profiles():
    return sorted(p.stem for p in (ROOT / "data" / "profiles").glob("*.json"))


@app.post("/sessions")
def start(req: StartReq):
    profile = None
    if req.profile:
        path = ROOT / "data" / "profiles" / f"{req.profile}.json"
        if not path.exists():
            raise HTTPException(404, "Unknown profile")
        profile = json.loads(path.read_text(encoding="utf-8"))
    s = Session(RULES, profile=profile)
    s.lang = req.lang
    SESSIONS[s.id] = s
    return {"session_id": s.id, "reply": s.greet(), "lang": s.lang}


@app.post("/sessions/{sid}/turn")
def turn(sid: str, req: TurnReq):
    return _get(sid).handle(req.text, asr_confidence=req.asr_confidence, lang=req.lang)


@app.post("/sessions/{sid}/document")
def document(sid: str, req: DocReq):
    return _get(sid).ingest_document(req.doc_type, req.fields)


@app.get("/sessions/{sid}/casefile.json")
def casefile_json(sid: str):
    return build_casefile(_get(sid)).model_dump(mode="json")


@app.get("/sessions/{sid}/casefile.html", response_class=HTMLResponse)
def casefile_html(sid: str):
    return render_html(build_casefile(_get(sid)))


@app.get("/sessions/{sid}/audit")
def audit(sid: str):
    return replay(_get(sid).audit.path)

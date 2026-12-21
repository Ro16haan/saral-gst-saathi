"""Deterministic rules engine. No LLM calls in this module."""
from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import yaml

from .logic import UNCLEAR, evaluate, missing_slots, unclear_slots
from .schemas import DocumentItem, Pathway, PathwayResult, RequirementResult, Status

ROOT = Path(__file__).resolve().parent.parent


class SourcePack:
    def __init__(self, path: Path = ROOT / "pack" / "sources.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.documents = {d["doc_id"]: d for d in data["documents"]}
        self.chunks = {c["id"]: c for c in data["chunks"]}

    def cite(self, chunk_id: str) -> dict:
        c = self.chunks[chunk_id]
        d = self.documents[c["doc_id"]]
        return {"id": chunk_id, "title": d["title"], "locator": c["locator"], "url": d["url"],
                "accessed": str(d["accessed"]), "summary_en": c["summary_en"],
                "summary_hi": c.get("summary_hi", "")}


class RuleSet:
    def __init__(self, path: Path = ROOT / "rules" / "gst_registration.yaml", pack: SourcePack | None = None):
        self.data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = self.data["version"]
        self.journey = self.data["journey"]
        self.constants = self.data.get("constants", {})
        self.slots = self.data["slots"]
        self.pack = pack or SourcePack()
        self.doc_slots = [d["have_slot"] for d in self.data["documents"]]
        self._validate()

    def _validate(self) -> None:
        """Every rule must cite chunks that exist in the source pack."""
        def check(ids, where):
            for cid in ids:
                if cid not in self.pack.chunks:
                    raise ValueError(f"{where} cites unknown source {cid}")
        for r in self.data["pathway_rules"]:
            check(r["sources"], r["id"])
        for r in self.data["requirements"]:
            check(r["sources"], r["id"])
        for r in self.data["composition_checks"]["checks"]:
            check(r["sources"], r["id"])
        for d in self.data["documents"]:
            check(d["sources"], d["id"])

    @property
    def askable(self) -> list[str]:
        out = [n for n, s in self.slots.items() if s.get("ask") != "never"]
        return out + [s for s in self.doc_slots if s not in out]

    # ---------- pathway ----------
    def _decide(self, slots: dict, lang: str) -> PathwayResult:
        pending: list[dict] = []
        for r in self.data["pathway_rules"]:
            v = evaluate(r["when"], slots, self.constants)
            if v is True:
                differing = [p for p in pending if p["outcome"] != r["outcome"]]
                if not differing:
                    return PathwayResult(outcome=Pathway(r["outcome"]), rule_id=r["id"],
                                         explanation=r["explain"].get(lang, r["explain"]["en"]),
                                         sources=r["sources"])
                return self._pending(differing, slots)
            if v is None:
                pending.append(r)
        if pending:
            return self._pending(pending, slots)
        return PathwayResult(outcome=Pathway.UNRESOLVED, explanation="No rule in the verified pack covers this case.")

    def _pending(self, rules: list[dict], slots: dict) -> PathwayResult:
        ask: list[str] = []
        unclear: list[str] = []
        for r in rules:
            for s in missing_slots(r["when"], slots, self.askable):
                if s not in ask:
                    ask.append(s)
            for s in unclear_slots(r["when"], slots):
                if s not in unclear:
                    unclear.append(s)
        return PathwayResult(outcome=Pathway.PENDING, ask=ask, unclear=unclear)

    def pathway(self, slots: dict, lang: str = "en") -> PathwayResult:
        res = self._decide(slots, lang)
        if res.outcome != Pathway.PENDING or res.ask:
            if res.outcome == Pathway.PENDING and res.ask:
                # Only ask the first blocking fact: one question at a time.
                res.ask = res.ask[:1]
            return res
        # Blocked only by "unclear" answers: branch over their possible values.
        branches = []
        unclear = res.unclear
        for combo in itertools.product([True, False], repeat=len(unclear)):
            trial = dict(slots)
            trial.update(dict(zip(unclear, combo)))
            r = self._decide(trial, lang)
            branches.append({"assume": dict(zip(unclear, combo)), "outcome": r.outcome.value,
                             "rule_id": r.rule_id, "sources": r.sources, "explanation": r.explanation})
        outcomes = {b["outcome"] for b in branches}
        if len(outcomes) == 1 and Pathway.PENDING.value not in outcomes:
            b = branches[0]
            return PathwayResult(outcome=Pathway(b["outcome"]), rule_id=b["rule_id"],
                                 explanation=b["explanation"], sources=b["sources"], unclear=unclear)
        means_unresolved = any(self.slots[s].get("unclear_means") == "unresolved" for s in unclear)
        sources = sorted({s for b in branches for s in b["sources"]})
        return PathwayResult(outcome=Pathway.UNRESOLVED if means_unresolved else Pathway.CONDITIONAL,
                             branches=branches, unclear=unclear, sources=sources)

    # ---------- requirements ----------
    def _status(self, rule: dict, slots: dict) -> Status:
        if "applicable_when" in rule and evaluate(rule["applicable_when"], slots, self.constants) is True:
            return Status.APPLICABLE
        if "conditional_when" in rule and evaluate(rule["conditional_when"], slots, self.constants) is True:
            return Status.CONDITIONAL
        if "not_applicable_when" in rule and evaluate(rule["not_applicable_when"], slots, self.constants) is True:
            return Status.NOT_APPLICABLE
        return Status.UNRESOLVED

    def requirements(self, slots: dict, pathway: str) -> list[RequirementResult]:
        s = dict(slots, _pathway=pathway)
        out = []
        for r in self.data["requirements"]:
            st = self._status(r, s)
            out.append(RequirementResult(id=r["id"], title=r["title"], status=st,
                                         note=r.get("conditional_note", "") if st == Status.CONDITIONAL else "",
                                         sources=r["sources"]))
        return out

    def composition(self, slots: dict, lang: str = "en") -> list[RequirementResult]:
        cfg = self.data["composition_checks"]
        if evaluate(cfg["only_if"], slots, self.constants) is not True:
            return []
        out = []
        for c in cfg["checks"]:
            if evaluate(c["met_when"], slots, self.constants) is True:
                st, note = Status.MET, ""
            elif evaluate(c["not_met_when"], slots, self.constants) is True:
                st, note = Status.NOT_MET, c["not_met_explain"].get(lang, c["not_met_explain"]["en"])
            else:
                st, note = Status.UNRESOLVED, ""
            out.append(RequirementResult(id=c["id"], title=c["title"], status=st, note=note, sources=c["sources"]))
        return out

    def composition_missing(self, slots: dict) -> list[str]:
        cfg = self.data["composition_checks"]
        if evaluate(cfg["only_if"], slots, self.constants) is not True:
            return []
        out: list[str] = []
        for c in cfg["checks"]:
            if evaluate(c["met_when"], slots, self.constants) is None and evaluate(c["not_met_when"], slots, self.constants) is None:
                out += [m for m in missing_slots(c["met_when"], slots, self.askable) if m not in out]
        return out

    # ---------- documents ----------
    def documents(self, slots: dict, pathway: str, lang: str = "en") -> tuple[list[DocumentItem], list[str]]:
        """Returns checklist and the facts still needed to build it."""
        s = dict(slots, _pathway=pathway)
        items: list[DocumentItem] = []
        need: list[str] = []
        for d in self.data["documents"]:
            req = evaluate(d["required_when"], s, self.constants)
            if req is None:
                for m in missing_slots(d["required_when"], s, self.askable):
                    if m not in need:
                        need.append(m)
                continue
            if not req:
                continue
            have = slots.get(d["have_slot"])
            status = "HAVE" if have is True else "MISSING" if have is False else "UNKNOWN"
            alt = d.get("alternatives", {})
            note = ""
            if "note_when" in d and evaluate(d["note_when"], s, self.constants) is True and status == "HAVE":
                note = d["note"].get(lang, d["note"]["en"])
            items.append(DocumentItem(id=d["id"], title=d["title"], status=status, sources=d["sources"],
                                      alternatives=(alt.get(lang, alt.get("en", "")) if status == "MISSING" else ""),
                                      note=note))
        return items, need

    def doc_slot_for(self, doc_id: str) -> str:
        return next(d["have_slot"] for d in self.data["documents"] if d["id"] == doc_id)

    def question(self, slot: str, lang: str, kind: str = "question") -> str:
        spec = self.slots.get(slot)
        if spec and kind in spec:
            return spec[kind].get(lang, spec[kind]["en"])
        if spec is None:
            doc = next((d for d in self.data["documents"] if d["have_slot"] == slot), None)
            title = doc["title"] if doc else slot
            return {"hi": f"Kya aapke paas yeh hai: {title}?",
                    "mr": f"Tumchyakade he aahe ka: {title}?"}.get(lang, f"Do you have this: {title}?")
        return slot


def coerce(spec: dict | None, value: Any) -> Any:
    if value == UNCLEAR or spec is None:
        return value
    t = spec.get("type")
    if t == "number":
        return float(value)
    if t == "bool":
        return bool(value)
    if t in ("str", "enum"):
        return str(value).lower().strip()
    return value

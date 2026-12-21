"""Regulatory-readiness decision pack, mock application and escalation draft."""
from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .dialogue import LABELS, OUTCOME_WORDS, Session, fmt_value
from .schemas import CaseFile, Pathway

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

DISCLAIMER = ("This decision pack is a preparation aid produced from published official material. "
              "It is not a registration, a compliance certificate or a decision by any authority. "
              "Nothing has been submitted. The final decision rests with the GST authority.")


def _escalation(s: Session) -> dict | None:
    p = s.pathway
    if p.outcome not in (Pathway.CONDITIONAL, Pathway.UNRESOLVED) and not any(not c.resolved for c in s.conflicts):
        return None
    facts = s.facts()
    lines = [f"- {LABELS.get(k, {'en': k})['en']}: {fmt_value(k, v, 'en')}" for k, v in facts.items()
             if k in LABELS or k in ("legal_structure", "premises", "sells_online")]
    if p.outcome == Pathway.CONDITIONAL:
        point = LABELS.get(p.unclear[0], {"en": p.unclear[0]})["en"]
        question = (f"Our facts leave one point unclear: {point}. Depending on it, the published rules give "
                    + " / ".join(f"{b['outcome']} (if {', '.join(f'{k}={v}' for k, v in b['assume'].items())})" for b in p.branches)
                    + ". Please confirm which applies to this business.")
    elif p.outcome == Pathway.UNRESOLVED:
        question = p.explanation or "The verified rules do not cover this case. Please advise on the applicable registration requirement."
    else:
        c = next(c for c in s.conflicts if not c.resolved)
        question = f"The information given and the documents disagree on {c.slot}. Please advise which record should be used."
    return {
        "to": "Jurisdictional GST office / GST practitioner (to be chosen by the applicant)",
        "subject": "Request for clarification before applying for GST registration",
        "body": ("Dear Sir/Madam,\n\nI am preparing to apply for GST registration and need clarification on one point "
                 "before I apply.\n\nQuestion:\n" + question + "\n\nRelevant facts (as stated by me):\n" + "\n".join(lines)
                 + "\n\nRules considered: " + ", ".join(p.sources) + "\n\nThank you.\n[Name]\n[Business name]\n[Contact]"),
        "status": "DRAFT - not sent",
    }


def _mock_application(s: Session) -> dict:
    """Fields of the application, filled ONLY from confirmed facts. Everything else is left blank."""
    f = {k: v for k, v in s.slots.items() if v.confirmed}
    val = lambda k: f[k].value if k in f else None
    business = s.business
    fields = [
        ("Legal name of business (as per PAN)", business.get("legal_name"), "profile" if business.get("legal_name") else None),
        ("Trade name", business.get("trade_name"), "profile" if business.get("trade_name") else None),
        ("PAN", None, None),
        ("State", (val("state") or "").title() or None, "state"),
        ("Constitution of business", (val("legal_structure") or "").title() or None, "legal_structure"),
        ("Reason to obtain registration", {"REQUIRED": "Crossing threshold / compulsory registration",
                                            "NOT_REQUIRED": "Voluntary basis"}.get(s.pathway.outcome.value) if s.pathway.outcome.value in ("REQUIRED",) or s.voluntary else None, "pathway"),
        ("Principal place of business: nature of possession", {"owned": "Own", "rented": "Rented", "consent": "Consent"}.get(val("premises")), "premises"),
        ("Goods or services", "Goods" if val("goods_only") is True else ("Goods and services" if val("goods_only") is False else None), "goods_only"),
        ("Mobile and email", None, None),
    ]
    rows = []
    for name, value, slot in fields:
        sv = f.get(slot) if slot else None
        rows.append({"field": name, "value": value,
                     "status": "FILLED" if value else "BLANK - to be entered by the applicant on the official portal",
                     "evidence": (sv.evidence if sv else ("organiser business profile" if slot == "profile" else ""))})
    return {"watermark": "MOCK DRAFT - NOT SUBMITTED - NOT AN APPROVAL",
            "form": "Application for registration (modelled on FORM GST REG-01, simplified)",
            "fields": rows}


def build_casefile(s: Session) -> CaseFile:
    facts = s.facts()
    # The pack is in English; the conversation stays in the user's language.
    pathway = s.rules.pathway(facts, "en") if s.pathway.outcome != Pathway.PENDING else s.pathway
    doc_pathway = s._doc_pathway()
    reqs = s.rules.requirements(facts, pathway.outcome.value)
    comp = s.rules.composition(facts, "en")
    docs, need = s.rules.documents(facts, doc_pathway, "en")
    blockers = [f"Missing document: {d.title}" for d in docs if d.status == "MISSING"]
    blockers += [f"Document status not confirmed: {d.title}" for d in docs if d.status == "UNKNOWN"]
    blockers += [f"Unresolved mismatch on {c.slot}" for c in s.conflicts if not c.resolved]
    blockers += [f"Fact still needed: {n}" for n in need]
    open_q = []
    if pathway.outcome == Pathway.CONDITIONAL:
        open_q.append(f"Clarify: {LABELS.get(pathway.unclear[0], {'en': pathway.unclear[0]})['en']}")
    if pathway.outcome == Pathway.UNRESOLVED:
        open_q.append(pathway.explanation or "Needs clarification from the GST authority")
    if pathway.outcome == Pathway.PENDING:
        open_q.append(f"Fact still needed: {', '.join(pathway.ask)}")
    registering = doc_pathway in ("REQUIRED", "VOLUNTARY")
    ready = registering and not blockers
    if pathway.outcome == Pathway.REQUIRED:
        nxt = ("Apply on the official GST portal within 30 days of becoming liable, using the checklist below." if ready
               else "Arrange the items under 'Blockers' first, then apply on the official GST portal within 30 days of becoming liable.")
    elif pathway.outcome == Pathway.NOT_REQUIRED:
        nxt = ("Registration is not required on these facts. Re-check if turnover grows, if you start selling to another State or online from more than one State. "
               + ("You chose to prepare for voluntary registration." if s.voluntary else "You may register voluntarily."))
    elif pathway.outcome == Pathway.CONDITIONAL:
        nxt = "Get the open point clarified using the escalation draft; prepare the documents meanwhile."
    else:
        nxt = "Send the escalation draft to the GST office or a GST practitioner before applying."
    cited = sorted({c for c in pathway.sources} | {c for r in reqs for c in r.sources} | {c for r in comp for c in r.sources}
                   | {c for d in docs for c in d.sources})
    return CaseFile(
        session_id=s.id, journey=s.rules.journey, rules_version=s.rules.version,
        business=s.business, facts=[v for v in s.slots.values()], pathway=pathway,
        pathway_history=s.pathway_history, requirements=reqs, composition_checks=comp, documents=docs,
        ready_to_apply=ready, blockers=blockers, conflicts=s.conflicts, open_questions=open_q,
        escalation=_escalation(s), mock_application=_mock_application(s) if registering or pathway.outcome != Pathway.NOT_REQUIRED else None,
        next_action=nxt, sources={c: s.rules.pack.cite(c) for c in cited},
        limitations=s.rules.data.get("pack_limitations", []), disclaimer=DISCLAIMER)


def render_html(cf: CaseFile) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    return env.get_template("casefile.html.j2").render(cf=cf, outcome_words=OUTCOME_WORDS)

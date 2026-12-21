"""Dialogue manager: explicit state machine over the deterministic rules engine.

States: GREET -> PATHWAY -> CLARIFY -> DOCS -> REVIEW -> DONE
REFUSE and ESCALATE are responses that can happen from any state without
losing context.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Optional

from . import guard
from .audit import AuditLog
from .engine import RuleSet, coerce
from .logic import UNCLEAR
from .nlu import Extraction, Proposal, RuleExtractor, detect_lang
from .schemas import Conflict, Pathway, PathwayResult, SlotValue, Turn

CONFIRM_THRESHOLD = 0.85

T = {
    "greet": {
        "en": "Namaste! I help small businesses work out whether they need GST registration and what documents to prepare. I don't submit anything or give approvals. Tell me about your business in your own words.",
        "hi": "Namaste! Main chhote vyapariyon ko yeh samajhne mein madad karta hoon ki GST registration zaroori hai ya nahin, aur kaunse documents chahiye. Main kuch submit nahin karta aur approval nahin deta. Apne vyapar ke baare mein apne shabdon mein bataiye.",
        "mr": "Namaskar! GST nondani garjechi aahe ka ani konti kagadpatre lagtil he samajavnyat mi madat karto. Mi kahihi sadar karat nahi kinva manjuri det nahi. Tumchya vyavsayabaddal sanga.",
    },
    "confirm": {
        "en": "The line wasn't clear. I heard: {items}. Is that right?",
        "hi": "Awaaz saaf nahin thi. Maine suna: {items}. Kya yeh sahi hai?",
        "mr": "Aavaj spashta navhta. Mi aikle: {items}. He barobar aahe ka?",
    },
    "confirm_retry": {
        "en": "Sorry, please tell me {label} again.",
        "hi": "Maaf kijiye, {label} ek baar phir bataiye.",
        "mr": "Maaf kara, {label} punha sanga.",
    },
    "pathway_changed": {
        "en": "That changes things. Earlier the result was: {old}. Now it is: {new}.",
        "hi": "Isse baat badal gayi. Pehle nateeja tha: {old}. Ab hai: {new}.",
        "mr": "Yamule nikal badalla. Aadhi: {old}. Aata: {new}.",
    },
    "source": {"en": "Source: {cite}.", "hi": "Sraot: {cite}.", "mr": "Sandarbh: {cite}."},
    "conditional": {
        "en": "This depends on one point that isn't clear: {point}. If {a}, then {oa}. If not, then {ob}. I'll note this for the GST office or a GST practitioner to confirm.",
        "hi": "Yeh ek baat par nirbhar hai jo saaf nahin hai: {point}. Agar {a}, to {oa}. Agar nahin, to {ob}. Main ise GST office ya GST practitioner se pushti ke liye note kar raha hoon.",
        "mr": "He eka mudyavar avalambun aahe: {point}. Jar {a}, tar {oa}. Nasel tar {ob}. He GST karyalayakadun khatri karnyasathi nondavto.",
    },
    "unresolved": {
        "en": "I can't decide this from the verified rules: {why} I'll prepare a note for the GST office or a GST practitioner.",
        "hi": "Verified niyamon se main yeh tay nahin kar sakta: {why} Main GST office ya GST practitioner ke liye ek note taiyar kar raha hoon.",
        "mr": "Pramanit niyamanvarun he tharvu shakat nahi: {why} GST karyalayasathi tipa tayar karto.",
    },
    "voluntary_offer": {
        "en": "Would you like to prepare for voluntary registration anyway?",
        "hi": "Kya aap phir bhi apni marzi se (voluntary) registration ki taiyari karna chahenge?",
        "mr": "Tari tumhala swechhene nondanichi tayari karaychi aahe ka?",
    },
    "docs_intro": {
        "en": "Now let's check documents. Which of these do you have: {items}?",
        "hi": "Ab documents dekhte hain. Inmein se kaunse aapke paas hain: {items}?",
        "mr": "Aata kagadpatre pahuya. Yatil konti tumchyakade aahet: {items}?",
    },
    "conflict": {
        "en": "There's a mismatch in {label}: you said {a}, but the {doc} shows {b}. Which is correct?",
        "hi": "Ek farq mila, {label} mein: aapne bataya {a}, par {doc} mein {b} hai. Kaunsa sahi hai?",
        "mr": "Ek farak aadhalla, {label} madhe: tumhi {a} sangitle, pan {doc} madhe {b} aahe. Konte barobar?",
    },
    "missing_doc": {
        "en": "Missing: {title}. {alt}",
        "hi": "Kami hai: {title}. {alt}",
        "mr": "Kami aahe: {title}. {alt}",
    },
    "blocked": {
        "en": "Until this is arranged, the application is not ready to file.",
        "hi": "Jab tak yeh intezaam nahin hota, application bharne ke liye taiyar nahin hai.",
        "mr": "He milepparyant arj bharnyas tayar nahi.",
    },
    "repeat_help": {
        "en": "If speaking is difficult here, you can type the answer, or ask to talk to a person.",
        "hi": "Agar bolne mein dikkat ho to jawab likh bhi sakte hain, ya kisi vyakti se baat karne ko keh sakte hain.",
        "mr": "Bolayla adchan asel tar uttar lihu shakta kinva vyaktishi bolayla sanga.",
    },
    "review": {
        "en": "Summary: {summary} Shall I prepare your decision pack and mock application draft?",
        "hi": "Saar: {summary} Kya main aapka decision pack aur mock application draft taiyar kar doon?",
        "mr": "Saransh: {summary} Mi tumcha nirnay sangrah ani masuda arj tayar karu ka?",
    },
    "done": {
        "en": "Your decision pack is ready. It is a preparation aid, not an approval; the final decision rests with the GST authority.",
        "hi": "Aapka decision pack taiyar hai. Yeh sirf taiyari ke liye hai, approval nahin; antim faisla GST adhikari ka hota hai.",
        "mr": "Tumcha nirnay sangrah tayar aahe. Hi fakt tayarisathi madat aahe, manjuri nahi.",
    },
    "back_to": {"en": "Coming back to my question: ", "hi": "Wapas mere sawaal par: ", "mr": "Majhya prashnakade parat: "},
    "why": {"en": "(Why I ask: {why})", "hi": "(Kyon pooch raha hoon: {why})", "mr": "(Ka vichartoy: {why})"},
}

OUTCOME_WORDS = {
    "REQUIRED": {"en": "registration is required", "hi": "registration zaroori hai", "mr": "nondani garjechi aahe"},
    "NOT_REQUIRED": {"en": "registration is not required now", "hi": "abhi registration zaroori nahin", "mr": "sadhya nondani garjechi nahi"},
    "CONDITIONAL": {"en": "it depends on an unclear point", "hi": "ek aspasht baat par nirbhar hai", "mr": "eka aspasht mudyavar avalambun"},
    "UNRESOLVED": {"en": "this needs confirmation from the GST office", "hi": "GST office se pushti chahiye", "mr": "GST karyalayachi khatri havi"},
}

LABELS = {
    "turnover_lakh": {"en": "this year's turnover", "hi": "is saal ka turnover", "mr": "ya varshacha turnover"},
    "prev_turnover_lakh": {"en": "last year's turnover", "hi": "pichhle saal ka turnover", "mr": "magil varshacha turnover"},
    "state": {"en": "State", "hi": "rajya", "mr": "rajya"},
    "goods_only": {"en": "whether you supply only goods", "hi": "kya aap sirf goods bechte hain", "mr": "tumhi fakt maal vikta ka"},
    "special_goods": {"en": "whether a product counts as pan masala or tobacco", "hi": "kya koi product pan masala ya tambaaku mein aata hai", "mr": "utpadan pan masala/tambakhu shrenit yete ka"},
    "interstate_supply": {"en": "sales to other States", "hi": "doosre rajya mein bikri", "mr": "dusrya rajyat vikri"},
}

DOC_SHORT = {
    "has_pan": {"en": "PAN card", "hi": "PAN card", "mr": "PAN card"},
    "has_aadhaar": {"en": "Aadhaar", "hi": "Aadhaar", "mr": "Aadhaar"},
    "has_partnership_deed": {"en": "partnership deed", "hi": "partnership deed", "mr": "bhagidari karar"},
    "has_ownership_doc": {"en": "property tax receipt, khata copy or electricity bill", "hi": "property tax receipt, khata copy ya bijli bill", "mr": "property tax pavti, khata prat kinva veej bil"},
    "has_landlord_ownership_doc": {"en": "landlord's ownership document", "hi": "makaan-maalik ka ownership document", "mr": "malakacha malki purava"},
    "has_landlord_id": {"en": "landlord's ID proof", "hi": "makaan-maalik ka ID proof", "mr": "malakacha olakhpatra"},
    "has_undertaking": {"en": "undertaking for premises without a rent agreement (Annexure V)", "hi": "rent agreement na hone ka undertaking (Annexure V)", "mr": "bhade karar nasalyache hamipatra (Annexure V)"},
    "has_premises_bill": {"en": "a bill or tax receipt for the address", "hi": "pate ka koi bill ya tax receipt", "mr": "pattyache bil kinva kar pavti"},
    "has_consent_letter": {"en": "owner's consent letter", "hi": "maalik ka consent letter", "mr": "malakache sammatipatra"},
    "has_owner_id": {"en": "owner's ID proof", "hi": "maalik ka ID proof", "mr": "malakacha olakhpatra"},
    "has_owner_ownership_doc": {"en": "owner's ownership document", "hi": "maalik ka ownership document", "mr": "malakacha malki purava"},
    "rent_agreement": {"en": "rent agreement", "hi": "rent agreement", "mr": "bhade karar"},
    "bill_in_own_name": {"en": "electricity or water bill in your name", "hi": "apne naam ka bijli ya paani bill", "mr": "tumchya navache veej/pani bil"},
}


ID_PATTERNS = [
    re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),          # Aadhaar-like 12 digits
    re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b"),               # PAN
    re.compile(r"\b\d{9,18}\b"),                                # bank account or other long numbers
]


def mask_ids(text: str) -> tuple[str, int]:
    """Remove ID numbers before anything is stored or logged. We only ever need to know
    whether a person HAS a document, never its number."""
    count = 0
    for pat in ID_PATTERNS:
        text, n = pat.subn("[ID number removed]", text)
        count += n
    return text, count


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def t(key: str, lang: str, **kw) -> str:
    d = T[key]
    return d.get(lang, d["en"]).format(**kw)


def label(slot: str, lang: str) -> str:
    d = LABELS.get(slot) or DOC_SHORT.get(slot) or {"en": slot}
    return d.get(lang, d["en"])


def fmt_value(slot: str, value: Any, lang: str) -> str:
    if slot.endswith("_lakh"):
        v = int(value) if float(value).is_integer() else value
        return f"Rs {v} lakh"
    if value == UNCLEAR:
        return {"en": "not clear", "hi": "saaf nahin", "mr": "aspasht"}.get(lang, "not clear")
    if isinstance(value, bool):
        return {"en": "yes" if value else "no", "hi": "haan" if value else "nahin", "mr": "ho" if value else "nahi"}.get(lang, str(value))
    return str(value).title()


class Session:
    def __init__(self, rules: RuleSet, profile: Optional[dict] = None, extractor=None, session_id: Optional[str] = None):
        self.id = session_id or uuid.uuid4().hex[:12]
        self.rules = rules
        self.extractor = extractor or RuleExtractor()
        self.audit = AuditLog(self.id)
        self.lang = "hi"
        self.state = "GREET"
        self.slots: dict[str, SlotValue] = {}
        self.slot_history: list[SlotValue] = []
        self.turns: list[Turn] = []
        self.conflicts: list[Conflict] = []
        self.expecting: Optional[str] = None
        self.pending: list[SlotValue] = []        # values waiting for read-back confirmation
        self.pathway = PathwayResult(outcome=Pathway.PENDING)
        self.pathway_history: list[dict] = []
        self.announced: Optional[str] = None
        self.clarified: set[str] = set()
        self.voluntary: Optional[bool] = None
        self.docs_intro_done = False
        self.asked: dict[str, int] = {}
        self.review_confirmed = False
        self.business = dict(profile or {})
        for k, v in (profile or {}).get("facts", {}).items():
            self._set(k, v, "profile", evidence="organiser business profile", confidence=1.0)
        self.audit.log("session_start", profile=profile or {}, rules_version=rules.version)

    # ---------------- public ----------------
    def greet(self) -> str:
        msg = t("greet", self.lang)
        self.state = "PATHWAY"
        self._say(msg)
        return msg

    def handle(self, text: str, asr_confidence: Optional[float] = None, lang: Optional[str] = None) -> dict:
        text, masked = mask_ids(text)
        if self.state == "GREET":
            self.state = "PATHWAY"
        detected = lang or detect_lang(text, self.lang)
        if detected != self.lang:
            self.audit.log("language_switch", frm=self.lang, to=detected)
        self.lang = detected
        tid = f"u{len(self.turns) + 1}"
        self.turns.append(Turn(id=tid, role="user", text=text, lang=self.lang, asr_confidence=asr_confidence))
        self.audit.log("turn_in", turn_id=tid, text=text, lang=self.lang, asr_confidence=asr_confidence)
        if masked:
            self.audit.log("pii_masked", turn_id=tid, count=masked)

        g = guard.check_input(text, self.lang)
        self.audit.log("guard", category=g.category)
        prefix: list[str] = []
        if g.category != "in_scope":
            prefix.append(g.response)
            if g.category == "evasion":
                return self._reply(prefix + [self._next(redo=True, back=True)])

        expecting = self.pending[0].name if self.pending else self.expecting
        if expecting and expecting.startswith("_"):
            expecting = None
        ex: Extraction = self.extractor.extract(text, expecting=None if self.pending else expecting)
        # Questions phrased so that "yes" means False (e.g. "do you ALSO charge for services?").
        for p in ex.proposals:
            spec = self.rules.slots.get(p.slot, {})
            if p.slot == expecting and spec.get("invert_yes") and p.evidence in ("haan", "nahi") and isinstance(p.value, bool):
                p.value = not p.value
            if p.slot == expecting and "yes_value" in spec and isinstance(p.value, bool):
                p.value = spec["yes_value"] if p.value else spec["no_value"]
        self.audit.log("extraction", proposals=[p.__dict__ for p in ex.proposals], yes=ex.yes, no=ex.no)

        # 1. Read-back confirmation of uncertain values (all pending values at once).
        if self.pending:
            names = {pc.name for pc in self.pending}
            corrected = [p for p in ex.proposals if p.slot in names and p.value != next(pc.value for pc in self.pending if pc.name == p.slot)]
            if corrected:
                # The user fixed some values; the others they let stand are taken as confirmed.
                fixed = {p.slot for p in corrected}
                keep = [pc for pc in self.pending if pc.name not in fixed]
                self.pending = []
                for pc in keep:
                    pc.confirmed = True
                    self._commit(pc)
                for p in corrected:
                    self._apply(p, asr_confidence, tid)
            elif ex.yes or [p for p in ex.proposals if p.slot in names]:
                for pc in self.pending:
                    pc.confirmed = True
                    self._commit(pc)
                self.pending = []
            elif ex.no:
                first = self.pending[0].name
                self.audit.log("confirm_rejected", slots=sorted(names))
                self.pending = []
                self.expecting = first
                return self._reply(prefix + [t("confirm_retry", self.lang, label=label(first, self.lang))])
            ex.proposals = [p for p in ex.proposals if p.slot not in names]

        # 2. Open conflict resolution
        for c in self.conflicts:
            if not c.resolved:
                p = ex.get(c.slot)
                if p:
                    c.resolved, c.resolution = True, f"user confirmed {p.value}"
                    self._set(c.slot, p.value, "speech" if asr_confidence is not None else "text",
                              evidence=p.evidence, evidence_id=tid, confidence=p.confidence, force=True)
                    ex.proposals = [q for q in ex.proposals if q.slot != c.slot]
                    self.audit.log("conflict_resolved", slot=c.slot, value=p.value)

        # 3. Clarification answer (goods_only)
        if self.expecting == "goods_only" and "goods_only" in self.clarified and not ex.get("goods_only"):
            if ex.yes:
                ex.proposals.append(Proposal("goods_only", False, "charges for work on others' goods", 0.9))
            elif ex.no:
                ex.proposals.append(Proposal("goods_only", True, "does not charge for work", 0.9))

        # 4. Voluntary choice
        if self.expecting == "_voluntary":
            if ex.yes:
                self.voluntary = True
            elif ex.no:
                self.voluntary = False

        # 5. Review confirmation
        if self.expecting == "_review" and ex.yes and not [p for p in ex.proposals if not p.slot.startswith("_")]:
            self.review_confirmed = True

        for p in ex.proposals:
            self._apply(p, asr_confidence, tid)

        if self.pending:
            items = "; ".join(f"{label(pc.name, self.lang)}: {fmt_value(pc.name, pc.value, self.lang)}" for pc in self.pending)
            return self._reply(prefix + [t("confirm", self.lang, items=items)])
        return self._reply(prefix + [self._next(back=bool(prefix))])

    def ingest_document(self, doc_type: str, fields: dict, doc_id: Optional[str] = None) -> dict:
        """Fields extracted from an uploaded document (OCR + LLM in production)."""
        doc_id = doc_id or f"doc{len(self.slot_history) + 1}"
        self.audit.log("document", doc_id=doc_id, doc_type=doc_type, fields=fields)
        for k, v in fields.items():
            self._set(k, v, "document", evidence=f"{doc_type}: {k}", evidence_id=doc_id, confidence=0.9)
        return self._reply([self._next()])

    def facts(self) -> dict:
        return {k: v.value for k, v in self.slots.items() if v.confirmed}

    # ---------------- internals ----------------
    def _apply(self, p: Proposal, asr_confidence: Optional[float], tid: str) -> None:
        src = "speech" if asr_confidence is not None else "text"
        conf = p.confidence * (asr_confidence if asr_confidence is not None else 1.0)
        self._set(p.slot, p.value, src, evidence=p.evidence, evidence_id=tid, confidence=conf)

    def _set(self, name: str, value: Any, source: str, evidence: str = "", evidence_id: str = "",
             confidence: float = 1.0, force: bool = False) -> None:
        spec = self.rules.slots.get(name)
        try:
            value = coerce(spec, value)
        except (TypeError, ValueError):
            self.audit.log("slot_rejected", slot=name, value=str(value), reason="type")
            return
        if name.endswith("_lakh") and value != UNCLEAR and not (0 <= value <= 100000):
            self.audit.log("slot_rejected", slot=name, value=value, reason="range")
            return
        if spec and spec.get("type") == "enum" and value not in spec["values"]:
            self.audit.log("slot_rejected", slot=name, value=value, reason="enum")
            return
        sv = SlotValue(name=name, value=value, source=source, evidence=evidence, evidence_id=evidence_id,
                       confidence=round(confidence, 3), confirmed=True)
        existing = self.slots.get(name)
        if existing and existing.value != value and not force:
            # A document disagreeing with what the user said (or the reverse) is a conflict.
            if (source == "document") != (existing.source == "document"):
                self.conflicts.append(Conflict(slot=name, values=[existing, sv]))
                self.audit.log("conflict", slot=name, said=existing.value, document=value)
                return
        needs_confirm = bool(spec and spec.get("confirm")) and source in ("speech", "text") and confidence < CONFIRM_THRESHOLD
        if needs_confirm and not force:
            sv.confirmed = False
            self.pending = [pc for pc in self.pending if pc.name != name] + [sv]
            self.audit.log("confirm_requested", slot=name, value=value, confidence=confidence)
            return
        self._commit(sv)

    def _commit(self, sv: SlotValue) -> None:
        old = self.slots.get(sv.name)
        self.slots[sv.name] = sv
        self.slot_history.append(sv)
        self.audit.log("slot_set", slot=sv.name, value=sv.value, old=old.value if old else None,
                       source=sv.source, evidence=sv.evidence, confidence=sv.confidence)

    def _open_conflict(self) -> Optional[Conflict]:
        return next((c for c in self.conflicts if not c.resolved), None)

    def _doc_pathway(self) -> str:
        p = self.pathway.outcome.value
        if p == "NOT_REQUIRED" and self.voluntary:
            return "VOLUNTARY"
        return p

    def _cite(self, ids: list[str]) -> str:
        out = []
        for i in ids[:2]:
            c = self.rules.pack.cite(i)
            out.append(f"CGST Act {c['locator']}" if c["title"].startswith("CGST Act") else c["locator"])
        return "; ".join(out)

    def _ask(self, slot: str, with_why: bool = True) -> str:
        self.expecting = slot
        n = self.asked.get(slot, 0)
        self.asked[slot] = n + 1
        spec = self.rules.slots.get(slot)
        if spec is None and slot in DOC_SHORT:
            q = {"en": "Do you have the {d}?", "hi": "Kya aapke paas {d} hai?", "mr": "Tumchyakade {d} aahe ka?"}[self.lang].format(d=label(slot, self.lang))
        else:
            q = self.rules.question(slot, self.lang)
        if with_why and n == 0 and spec and "why" in spec:
            q += " " + t("why", self.lang, why=spec["why"].get(self.lang, spec["why"]["en"]))
        if n >= 2:
            q += " " + t("repeat_help", self.lang)
            self.audit.log("repeat_question", slot=slot, times=n + 1)
        return q

    def _pathway_message(self, p: PathwayResult) -> str:
        lang = self.lang
        if p.outcome == Pathway.CONDITIONAL:
            slot = p.unclear[0]
            a = next(b for b in p.branches if b["assume"][slot] is True)
            b = next(b for b in p.branches if b["assume"][slot] is False)
            yes_word = {"en": "yes", "hi": "haan", "mr": "ho"}.get(lang, "yes")
            msg = t("conditional", lang, point=label(slot, lang), a=yes_word,
                    oa=OUTCOME_WORDS[a["outcome"]][lang], ob=OUTCOME_WORDS[b["outcome"]][lang])
        elif p.outcome == Pathway.UNRESOLVED:
            msg = t("unresolved", lang, why=p.explanation or "")
        else:
            msg = p.explanation
        if p.sources:
            msg += " " + t("source", lang, cite=self._cite(p.sources))
        return guard.check_output(msg)

    def _next(self, redo: bool = False, back: bool = False) -> str:
        parts: list[str] = []
        facts = self.facts()
        new = self.rules.pathway(facts, self.lang)

        # Announce a change of outcome caused by new facts.
        prev = self.pathway
        changed_outcome = new.outcome != prev.outcome or (new.rule_id != prev.rule_id and new.outcome != Pathway.PENDING)
        if changed_outcome:
            self.pathway_history.append({"outcome": new.outcome.value, "rule_id": new.rule_id,
                                         "facts": dict(facts), "turn": len(self.turns)})
            self.audit.log("pathway", outcome=new.outcome.value, rule_id=new.rule_id, ask=new.ask,
                           branches=new.branches)
        self.pathway = new
        decided = new.outcome != Pathway.PENDING
        if decided and self.announced and self.announced != f"{new.outcome.value}:{new.rule_id}":
            old = self.announced.split(":")[0]
            if old != new.outcome.value:
                parts.append(t("pathway_changed", self.lang, old=OUTCOME_WORDS[old][self.lang],
                               new=OUTCOME_WORDS[new.outcome.value][self.lang]))
            parts.append(self._pathway_message(new))
            self.announced = f"{new.outcome.value}:{new.rule_id}"
            self.state = "DOCS" if self.state in ("REVIEW", "DONE") else self.state
            self.review_confirmed = False

        # 1. Conflicts block progress until the user resolves them.
        c = self._open_conflict()
        if c:
            self.expecting = c.slot
            a, b = c.values[0], c.values[1]
            doc = (b.evidence if b.source == "document" else a.evidence).split(":")[0].replace("_", " ")
            said, shown = (a, b) if b.source == "document" else (b, a)
            parts.append(t("conflict", self.lang, label=label(c.slot, self.lang),
                           a=fmt_value(c.slot, said.value, self.lang), b=fmt_value(c.slot, shown.value, self.lang), doc=doc))
            return " ".join(parts)

        # 2. Pathway facts.
        if not decided:
            # One precise clarification before accepting an "unclear" answer.
            if new.ask:
                prefix = t("back_to", self.lang) if back else ""
                return " ".join(parts + [prefix + self._ask(new.ask[0])])
            return " ".join(parts) or self._ask("turnover_lakh")

        if "goods_only" in new.unclear and "goods_only" not in self.clarified:
            self.clarified.add("goods_only")
            self.expecting = "goods_only"
            return " ".join(parts + [self.rules.question("goods_only", self.lang, "clarify")])

        if not self.announced:
            parts.append(self._pathway_message(new))
            self.announced = f"{new.outcome.value}:{new.rule_id}"

        # 3. Composition scheme, only if the user asked about it.
        comp_missing = self.rules.composition_missing(facts)
        if comp_missing:
            return " ".join(parts + [self._ask(comp_missing[0])])
        comp = self.rules.composition(facts, self.lang)
        if comp and self.asked.get("_composition_told", 0) == 0:
            self.asked["_composition_told"] = 1
            failed = [c for c in comp if c.status.value == "NOT_MET"]
            if failed:
                parts.append(" ".join(c.note for c in failed) + " " + t("source", self.lang, cite=self._cite(failed[0].sources)))
            elif all(c.status.value == "MET" for c in comp):
                parts.append({"en": "On the conditions I can check, you appear to meet the published composition conditions; the GST office decides finally.",
                              "hi": "Jin sharton ko main check kar sakta hoon, un par aap composition ki published sharton ko poora karte dikhte hain; antim faisla GST office karega.",
                              "mr": "Tapasta yenarya atinvarun tumhi composition atinchi purtata karta ase disate; antim nirnay GST karyalayacha."}[self.lang])

        # 4. Voluntary option.
        if new.outcome == Pathway.NOT_REQUIRED and self.voluntary is None:
            self.expecting = "_voluntary"
            return " ".join(parts + [t("voluntary_offer", self.lang)])
        if new.outcome == Pathway.NOT_REQUIRED and self.voluntary is False:
            return self._review(parts)

        # 5. Documents.
        self.state = "DOCS" if self.state not in ("REVIEW", "DONE") else self.state
        items, need = self.rules.documents(facts, self._doc_pathway(), self.lang)
        if need:
            return " ".join(parts + [self._ask(need[0])])
        unknown = [d for d in items if d.status == "UNKNOWN"]
        if unknown:
            if not self.docs_intro_done:
                self.docs_intro_done = True
                names = ", ".join(label(self.rules.doc_slot_for(d.id), self.lang) for d in unknown)
                self.expecting = self.rules.doc_slot_for(unknown[0].id)
                return " ".join(parts + [t("docs_intro", self.lang, items=names)])
            return " ".join(parts + [self._ask(self.rules.doc_slot_for(unknown[0].id), with_why=False)])
        noted = [d for d in items if d.note]
        if noted and self.asked.get("_notes_told", 0) == 0:
            self.asked["_notes_told"] = 1
            parts += [d.note for d in noted]
        missing = [d for d in items if d.status == "MISSING"]
        if missing and self.asked.get("_missing_told", 0) == 0:
            self.asked["_missing_told"] = 1
            alts = []
            for d in missing:
                parts.append(t("missing_doc", self.lang, title=label(self.rules.doc_slot_for(d.id), self.lang), alt=""))
                if d.alternatives and d.alternatives not in alts:
                    alts.append(d.alternatives)
            parts += alts[:1]
            if self._doc_pathway() in ("REQUIRED", "VOLUNTARY"):
                parts.append(t("blocked", self.lang))
        return self._review(parts)

    def _review(self, parts: list[str]) -> str:
        if self.review_confirmed:
            self.state = "DONE"
            self.expecting = None
            return " ".join(parts + [t("done", self.lang)])
        self.state = "REVIEW"
        self.expecting = "_review"
        facts = self.facts()
        summary_bits = [f"{label(k, self.lang)}: {fmt_value(k, v, self.lang)}" for k, v in facts.items() if k in LABELS]
        summary = "; ".join(summary_bits) + ". " + _cap(OUTCOME_WORDS[self.pathway.outcome.value][self.lang]) + "."
        return " ".join(parts + [t("review", self.lang, summary=summary)])

    def _say(self, text: str) -> None:
        guard.check_output(text)
        self.turns.append(Turn(id=f"a{len(self.turns) + 1}", role="assistant", text=text, lang=self.lang))
        self.audit.log("turn_out", text=text, state=self.state, expecting=self.expecting)

    def _reply(self, parts: list[str]) -> dict:
        text = re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
        self._say(text)
        return {"reply": text, "lang": self.lang, "state": self.state, "expecting": self.expecting,
                "pathway": self.pathway.model_dump(), "facts": {k: v.model_dump() for k, v in self.slots.items()},
                "pending_confirm": [pc.model_dump() for pc in self.pending],
                "conflicts": [c.model_dump() for c in self.conflicts if not c.resolved]}

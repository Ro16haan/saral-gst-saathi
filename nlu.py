"""Fact extraction from code-mixed Hindi / Marathi / English (romanised).

Two extractors share one output format:
- RuleExtractor: deterministic, offline, used in tests and as a fallback.
- LLMExtractor (app/llm.py): used in production when an API key is set.
Both only PROPOSE slot values with evidence spans; the dialogue manager
validates, confirms and stores them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .logic import UNCLEAR

YES = r"\b(haan|haa|han|ha|ho|hoy|yes|yeah|ji|jee|bilkul|sahi|correct|barobar|hai na)\b"
NO = r"\b(nahi|nahin|nai|na|no|nope|nako|naahi|mat)\b"

STATES = {
    "maharashtra": ["maharashtra", "mumbai", "pune", "nagpur", "nashik", "thane", "aurangabad", "kolhapur"],
    "gujarat": ["gujarat", "ahmedabad", "surat", "vadodara", "rajkot"],
    "karnataka": ["karnataka", "bengaluru", "bangalore", "mysuru", "mysore"],
    "madhya pradesh": ["madhya pradesh", "indore", "bhopal", "jabalpur"],
    "uttar pradesh": ["uttar pradesh", "lucknow", "kanpur", "varanasi", "noida"],
    "delhi": ["delhi", "dilli"],
    "telangana": ["telangana", "hyderabad"],
    "tamil nadu": ["tamil nadu", "chennai", "madras", "coimbatore"],
    "rajasthan": ["rajasthan", "jaipur", "jodhpur", "udaipur"],
    "west bengal": ["west bengal", "kolkata", "calcutta"],
    "manipur": ["manipur", "imphal"],
    "mizoram": ["mizoram", "aizawl"],
    "nagaland": ["nagaland", "kohima", "dimapur"],
    "tripura": ["tripura", "agartala"],
    "uttarakhand": ["uttarakhand", "dehradun"],
    "goa": ["goa", "panaji"],
    "chhattisgarh": ["chhattisgarh", "raipur"],
    "bihar": ["bihar", "patna"],
    "punjab": ["punjab", "ludhiana", "amritsar"],
    "kerala": ["kerala", "kochi", "trivandrum"],
}

HINDI_NUM = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "das": 10, "dus": 10,
    "pandrah": 15, "bees": 20, "pachchis": 25, "pachees": 25, "pacchis": 25, "pachis": 25, "tees": 30, "paintees": 35, "chalis": 40,
    "chaalis": 40, "pachas": 50, "pachaas": 50, "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    # Marathi
    "veesa": 20, "tees_mr": 30, "pastis": 35, "chalees": 40, "pannas": 50,
}

LANG_MARKERS = {
    "mr": ["aahe", "aahet", "aamhi", "amhi", "majha", "maza", "majhi", "mazhi", "tumhi", "karto", "vikto",
           "vikta", "bhaade", "bhadyachi", "swatahachi", "pan jaato", "jaato", "naahi", "kay", "aamcha",
           "aamchi", "hoy", "nako", "dukan aahe"],
    "hi": ["hai", "hain", "nahi", "nahin", "kya", "mera", "meri", "hum", "bechte", "karte", "bhi", "kiraye",
           "apni", "haan", "jaata", "dukaan", "lakh ka", "chahiye", "kaise", "kitna",
           "main", "hoon", "hun", "akeli", "akela", "pe", "par", "mein", "ji"],
}


def detect_lang(text: str, default: str = "hi") -> str:
    """Best guess of the language. Short replies with no clear markers keep `default`."""
    t = f" {text.lower()} "
    if re.search(r"[\u0900-\u097F]", text):
        return "mr" if any(w in text for w in ["आहे", "आम्ही", "माझा", "नाही आहे"]) else "hi"
    scores = {k: sum(1 for w in v if f" {w} " in t or f" {w}" in t) for k, v in LANG_MARKERS.items()}
    if scores["mr"] > scores["hi"]:
        return "mr"
    if scores["hi"] > 0:
        return "hi"
    english = len(re.findall(r"\b(the|is|are|we|i|my|our|do|does|have|sell|business|and|with|in|of|to)\b", t))
    return "en" if english >= 2 else default


@dataclass
class Proposal:
    slot: str
    value: object
    evidence: str
    confidence: float = 1.0


@dataclass
class Extraction:
    proposals: list[Proposal] = field(default_factory=list)
    yes: bool = False
    no: bool = False
    lang: str = "hi"
    correction: bool = False

    def get(self, slot: str):
        return next((p for p in self.proposals if p.slot == slot), None)


def _span(m: re.Match) -> str:
    return m.group(0).strip()


class RuleExtractor:
    def extract(self, text: str, expecting: str | None = None) -> Extraction:
        t = " " + text.lower().replace("₹", " rs ").replace(",", " , ") + " "
        ex = Extraction(lang=detect_lang(text))
        add = lambda slot, val, ev, conf=1.0: ex.proposals.append(Proposal(slot, val, ev, conf))

        ex.correction = bool(re.search(r"\b(actually|asal mein|darasal|ek baat|bhool gaya|bhool gayi|sorry|wait|ruko|thamba|vasaravla)\b", t))

        # --- turnover (prefer "pichhle saal" for previous year) ---
        for m in re.finditer(r"(\d+(?:\.\d+)?|[a-z_]+)\s*(lakh|lac|lakhs|lacs|l\b|crore|cr\b)", t):
            raw, unit = m.group(1), m.group(2)
            if raw.replace(".", "", 1).isdigit():
                val = float(raw)
            elif raw in HINDI_NUM:
                val = float(HINDI_NUM[raw])
            else:
                continue
            if unit.startswith("cr"):
                val *= 100
            window = t[max(0, m.start() - 40): m.start()]
            prev = re.search(r"(pichhle|pichle|last|previous|magil|maagchya|gaya|gaye) (saal|year|varsh|varshi)", window + t[m.end():m.end() + 30])
            add("prev_turnover_lakh" if prev else "turnover_lakh", val, _span(m), 0.95)

        # --- state ---
        for state, words in STATES.items():
            for w in words:
                mm = re.search(rf"\b{re.escape(w)}\b", t)
                if mm:
                    ctx = t[max(0, mm.start() - 30): mm.end() + 40]
                    # "Gujarat bhi jaata hai" is a destination, not the home State.
                    if re.search(r"(bhi|pan|ko|la|mein bhejte|jaata|jata|jaate|bhejte|pathavto|supply)", t[mm.end(): mm.end() + 25]) and not re.search(r"(se|madhun|from|mein hai|madhe aahe|located|based)", t[mm.end(): mm.end() + 12]):
                        add("interstate_supply", True, ctx.strip(), 0.9)
                    else:
                        if not ex.get("state"):
                            add("state", state, ctx.strip(), 0.95)
                    break

        # --- inter-State ---
        if re.search(r"(doosre|dusre|dusrya|other|baahar ke|bahar ke|itar)\s+(state|states|rajya|rajyon|rajyat|rajyaat)", t) or \
           re.search(r"\b(outside (the )?state|out of state|inter[- ]?state)\b", t):
            neg = re.search(r"(doosre|dusre|dusrya|other|bahar ke|itar)\s+(state|rajya|rajyat)\w*\s+(\w+\s+){0,3}(nahi|nahin|nai|no|naahi)", t)
            add("interstate_supply", not bool(neg), "doosre rajya", 0.9)
        if re.search(r"\b(sirf|keval|fakt|only|just)\s+(local|apne (shahar|sheher|state|rajya)|maharashtra|nagpur|shahar)", t) or \
           re.search(r"\b(local hi|sirf yahin|fakt ithech)\b", t):
            if not ex.get("interstate_supply"):
                add("interstate_supply", False, "sirf local", 0.85)

        # --- online ---
        mm = re.search(r"\b(amazon|flipkart|meesho|jiomart|online|e-?commerce|website|app pe|app par)\b", t)
        if mm:
            neg = re.search(r"(online|amazon|flipkart|meesho)\s+(\w+\s+){0,3}(nahi|nahin|nai|no|naahi|nako)\b|\b(no|not|nahi)\s+(online|amazon)", t)
            add("sells_online", not bool(neg), _span(mm), 0.95)
        if re.search(r"(ek se zyada|kai|multiple|more than one|anek|don|do|teen)\s+(state|states|rajya|rajyon|rajyat)\s+(se|madhun|from)", t):
            add("online_multi_state", True, "multiple states", 0.85)
        if re.search(r"(sirf|keval|fakt|only)\s+(ek|one|eka)\s+(state|rajya|rajyat)", t):
            add("online_multi_state", False, "only one state", 0.85)

        # --- goods only vs services (ambiguity on job work) ---
        mm = re.search(r"\b(job ?work|pees(na|te|ke)? (bhi )?de(te|ti|ta)|peesai|pisai|dalun deto|dalun dete|daloon|dalat|doosron ka (masala|maal)|dusryancha|service bhi|seva bhi|packing (karke|kar ke) dete)\b", t)
        if mm and re.search(r"^\W*(\w+\W+){0,3}?(nahi|nahin|naahi|nai|not|no)\b", t[mm.end():]):
            add("goods_only", True, t[mm.start(): mm.end() + 25].strip(), 0.85)
        elif mm:
            add("goods_only", UNCLEAR, _span(mm), 0.8)
        elif re.search(r"\b(sirf|keval|fakt|only)\s+(maal|saamaan|saman|goods|masala|products?)\s+(bech|vik|sell)", t):
            add("goods_only", True, "sirf maal bechte", 0.9)
        if re.search(r"\b(service|services|seva|consulting|repair|salon)\b", t) and not ex.get("goods_only") and not re.search(r"no service|service nahi", t):
            add("goods_only", False, "service", 0.8)

        # --- excluded products ---
        mm = re.search(r"\b(mukhwas|supari|pan masala|paan masala|mouth ?freshener|meetha paan)\b", t)
        if mm and not re.search(r"\b(gutka|tobacco|tambaaku|tambakhu|ice ?cream|kulfi)\b", t):
            add("special_goods", UNCLEAR, _span(mm), 0.8)
        elif re.search(r"\b(gutka|tobacco|tambaaku|tambakhu|ice ?cream|kulfi|khaini|zarda)\b", t):
            neg = re.search(r"(gutka|tobacco|tambaaku|tambakhu|ice ?cream|pan masala)\s+(\w+\s+){0,3}(nahi|nahin|no|naahi)", t)
            add("special_goods", not bool(neg), "excluded product", 0.9)
        elif re.search(r"\b(masala|masale|spice|spices|atta|aata|namkeen|papad|achar|pickle|kapda|kapde|garments?|furniture)\b", t):
            if not re.search(r"(pan|paan)\s+masala", t):
                add("special_goods", False, "product named", 0.75)

        # --- legal structure ---
        if re.search(r"\b(pvt|private limited|ltd|limited company|llp|company|trust|society)\b", t):
            add("legal_structure", "other", "company/LLP/other", 0.9)
        elif re.search(r"\b(partner|partnership|bhagidar|bhagidari)\b", t):
            add("legal_structure", "partnership", "partnership", 0.9)
        elif re.search(r"\b(akel[ae]|akeli|khud ka|meri apni|mera apna|proprietor|proprietorship|ekta|majha swatahacha|sole)\b", t):
            add("legal_structure", "proprietorship", "proprietor", 0.85)

        # --- premises ---
        if re.search(r"\b(kiraye|kiraya|kiray|rent|rented|bhade|bhadyachi|lease)\b", t) and not re.search(r"rent agreement", t):
            add("premises", "rented", "kiraye", 0.9)
        elif re.search(r"\b(rishtedaar|relative|bhai ki|papa ki|chacha ki|mama ki|consent|ijaazat|parvangi|shared)\b", t):
            add("premises", "consent", "ijaazat", 0.85)
        elif re.search(r"\b(apni (dukaan|jagah|building)|khud ki (dukaan|jagah)|own(ed)? (shop|place|premises)|swatahachi|apna (ghar|makaan))\b", t):
            add("premises", "owned", "apni jagah", 0.9)

        # --- rent agreement and bill ---
        mm = re.search(r"(rent |lease |kiraye ka |bhade )?(agreement|karar|kararnama)", t)
        if mm:
            neg = re.search(r"(agreement|karar)\s+(\w+\s+){0,3}(nahi|nahin|nai|no|naahi)|\bno (rent )?agreement", t)
            add("rent_agreement", not bool(neg), _span(mm), 0.9)
            if re.search(r"\b(registered|register(ed)? hai|nondanikrut)\b", t) and not re.search(r"(not|nahi|nahin) registered|registered nahi|registered nahin", t):
                add("rent_agreement_registered", True, "registered", 0.85)
            elif re.search(r"(not|nahi|nahin) registered|registered nahi|registered nahin|notary wala|stamp paper", t):
                add("rent_agreement_registered", False, "not registered", 0.85)
        mm = re.search(r"((bijli|light|electricity|paani|water|veej)\s*(ka |che |chi )?)?\bbill\b", t)
        if mm:
            window = t[mm.start(): mm.end() + 60]
            if re.search(r"(mere|meri|apne|my|maza|majhya|majha|own)\s*(naam|name|navavar)", window) and not re.search(r"(nahi|nahin|no|not|naahi)", window):
                add("bill_in_own_name", True, window.strip(), 0.85)
            elif re.search(r"(maalik|malik|owner|landlord|malak|uske|unke|unka|uska)", window) or re.search(r"(nahi|nahin|not|naahi)", window):
                add("bill_in_own_name", False, window.strip(), 0.85)
            if not ex.get("has_ownership_doc") and not re.search(r"(nahi|nahin|not|naahi)", window):
                add("has_ownership_doc", True, window.strip(), 0.8)
            no_bill = re.search(r"(koi|ek bhi|any)\s+(\w+\s+){0,2}bill\s+(\w+\s+){0,2}(nahi|nahin|naahi)|\bno bill", t)
            add("has_premises_bill", not bool(no_bill), window.strip(), 0.85)

        # --- documents named in a list ---
        for seg in re.split(r",|\baur\b|\band\b|\bani\b|\.|;", t):
            neg = bool(re.search(NO, seg))
            if re.search(r"\bpan\b(?!\s*masala)", seg):
                add("has_pan", not neg, seg.strip(), 0.9)
            if re.search(r"\baadhaar|\badhar|\baadhar", seg):
                add("has_aadhaar", not neg, seg.strip(), 0.9)
            if re.search(r"partnership deed|\bdeed\b", seg):
                add("has_partnership_deed", not neg, seg.strip(), 0.9)
            if re.search(r"affidavit|halafnama|pratidnyapatra", seg):
                add("has_affidavit", not neg, seg.strip(), 0.9)
            if re.search(r"undertaking|vachan ?patra|hami ?patra|hamipatra", seg):
                add("has_undertaking", not neg, seg.strip(), 0.9)
            if re.search(r"consent letter|ijaazat patra|sammatipatra|noc", seg):
                add("has_consent_letter", not neg, seg.strip(), 0.9)
            if re.search(r"property tax|khata|tax receipt", seg):
                add("has_ownership_doc", not neg, seg.strip(), 0.9)
            if re.search(r"(maalik|malik|owner|landlord|malak).{0,20}(id|aadhaar|pehchaan|olakh)", seg):
                slot = "has_owner_id" if re.search(r"owner|malak", seg) else "has_landlord_id"
                add(slot, not neg, seg.strip(), 0.85)

        # --- composition interest ---
        if re.search(r"\b(composition|kam tax wali|chhote vyapari wali scheme|1 ?percent wali)\b", t):
            add("wants_composition", True, "composition", 0.95)

        # --- bare yes / no for the question just asked ---
        ex.yes = bool(re.search(YES, t)) and not re.search(NO, t)
        ex.no = bool(re.search(NO, t)) and not ex.yes
        # A bare yes/no answers the question just asked, but only if the reply
        # carried no other facts (e.g. "nahi, bill maalik ke naam pe hai").
        bare = len(t.split()) <= 4 or not ex.proposals
        if expecting and not ex.get(expecting) and bare:
            if re.search(r"\b(pata nahi|maloom nahi|nahi pata|not sure|confused|sure nahi|mahit nahi|shayad)\b", t):
                if expecting in ("goods_only", "special_goods"):
                    add(expecting, UNCLEAR, "not sure", 0.9)
                ex.yes = ex.no = False
            elif ex.yes and expecting not in ("turnover_lakh", "prev_turnover_lakh", "state"):
                add(expecting, True, "haan", 0.9)
            elif ex.no and expecting not in ("turnover_lakh", "prev_turnover_lakh", "state"):
                add(expecting, False, "nahi", 0.9)
            # bare number answer to a turnover question
            if expecting in ("turnover_lakh", "prev_turnover_lakh") and not ex.get(expecting):
                n = re.search(r"\b(\d+(?:\.\d+)?)\b", t)
                if n:
                    add(expecting, float(n.group(1)), n.group(0), 0.8)
            if expecting == "legal_structure" and not ex.get("legal_structure") and re.search(r"\b(main|mai|me|mera|i|mi)\b", t):
                add("legal_structure", "proprietorship", "main akela", 0.7)
        return ex

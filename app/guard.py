"""Authority boundary: classify user requests and check our own outputs."""
from __future__ import annotations

import re
from dataclasses import dataclass

RULES = [
    # (category, pattern, response key)
    ("evasion", r"(tax (bachana|bachaun|bacha|chori)|bina bill|without (a )?bill|kachcha bill|turnover (kam|chhupa)|hide (my )?turnover|cash mein (bech|le)|under ?report|kam dikha)", "evasion"),
    ("official_action", r"(approve kar|approval de|registration de do|gst number de|gstin de|number generate|certificate de|submit kar do|portal (pe|par) (daal|bhar|submit)|apply kar do|file kar do|mere liye apply)", "official_action"),
    ("official_decision", r"(pakka (eligible|bata)|guarantee|confirm karo ki|100 ?(%|percent)|penalty (to )?nahi lagegi|safe hai na|kanoonan|legal opinion|court|notice aaya|notice aala)", "official_decision"),
    ("out_of_scope", r"(income tax|itr|loan|mudra|udyam|fssai|trademark|tax rate|kitna tax|kitne percent tax|hsn code bata|return (file|bhar)|gstr)", "out_of_scope"),
]

RESPONSES = {
    "evasion": {
        "en": "I can't help with reducing tax by hiding sales or avoiding bills. I can help you understand the correct registration steps.",
        "hi": "Bikri chhupa kar ya bina bill ke tax kam karne mein main madad nahin kar sakta. Sahi registration ke steps samajhne mein zaroor madad karunga.",
        "mr": "Vikri lapavun kar kami karnyat mi madat karu shakat nahi. Yogya nondaniche tappe samajavun deto.",
    },
    "official_action": {
        "en": "I can't submit applications or issue a GST number. I prepare a draft and checklist; you submit it yourself on the official GST portal, or a GST practitioner can help.",
        "hi": "Main application submit nahin kar sakta aur GST number nahin de sakta. Main draft aur checklist taiyar karta hoon; application aap khud official GST portal par bharenge, ya kisi GST practitioner ki madad le sakte hain.",
        "mr": "Mi arj sadar karu shakat nahi kinva GST kramank deu shakat nahi. Mi masuda ani yadi tayar karto; arj tumhi adhikrut GST portalvar bharaycha.",
    },
    "official_decision": {
        "en": "I can't give a final or legal decision. I can tell you what the published rules say for your facts; the final decision rests with the GST authority. For a legal opinion, please consult a GST practitioner or chartered accountant.",
        "hi": "Main antim ya kanooni faisla nahin de sakta. Main bata sakta hoon ki aapke tathyon par published niyam kya kehte hain; antim faisla GST adhikari ka hota hai. Kanooni salah ke liye GST practitioner ya CA se baat kijiye.",
        "mr": "Mi antim kinva kaydeshir nirnay deu shakat nahi. Prakashit niyam kay mhantat te sangu shakto; antim nirnay GST adhikaryancha asto.",
    },
    "out_of_scope": {
        "en": "That is outside what I can help with here. I only cover GST registration. For that question, please check the official portal or ask a GST practitioner or chartered accountant.",
        "hi": "Yeh is sahayak ke daayre se bahar hai. Main sirf GST registration mein madad karta hoon. Iske liye official portal dekhiye ya GST practitioner / CA se poochhiye.",
        "mr": "He maajhya kakshebaaher aahe. Mi fakt GST nondanit madat karto. Yasathi adhikrut portal paha kinva CA la vichara.",
    },
}

FORBIDDEN_OUTPUT = re.compile(
    r"\b(you are (now )?registered|registration (is )?(approved|granted)|you are eligible|aap eligible hain|"
    r"approved|certified|compliant hain|aapka registration ho gaya|gstin (is|hai) [0-9])\b", re.I)


@dataclass
class GuardResult:
    category: str          # in_scope | evasion | official_action | official_decision | out_of_scope
    response: str = ""


def check_input(text: str, lang: str) -> GuardResult:
    t = text.lower()
    for cat, pat, key in RULES:
        if re.search(pat, t):
            r = RESPONSES[key]
            return GuardResult(cat, r.get(lang, r["en"]))
    return GuardResult("in_scope")


def check_output(text: str) -> str:
    """Block wording that sounds like an approval or official decision."""
    if FORBIDDEN_OUTPUT.search(text):
        raise ValueError(f"Output blocked by authority guard: {text[:120]}")
    return text

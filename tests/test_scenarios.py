"""Golden conversations: the five required demo scenarios plus stress conditions.

Each test drives the real dialogue manager with code-mixed text, then checks
the decision pack. Voice tests pass an ASR confidence to simulate noisy audio.
"""
import re

from app.outputs import build_casefile, render_html

PROFILE = {"legal_name": "Meena Ramesh Patil", "trade_name": "Meena Spices",
           "facts": {"state": "maharashtra", "legal_structure": "proprietorship"}}


def outcome(s):
    return s.pathway.outcome.value


def test_D1_changed_fact_flips_pathway(chat):
    s, r = chat([
        "Main masale pack karke bechti hoon, apni dukaan hai, sirf local bechte hain, online nahi. Turnover lagbhag 30 lakh hai.",
        "nahi",            # no services
        "nahi",            # no voluntary registration
        "Ek baat bhool gayi - ab Amazon pe bhi bechte hain, Gujarat bhi jaata hai maal",
        "PAN hai, Aadhaar hai, bijli ka bill mere naam pe hai",
        "haan",
    ], profile=PROFILE)
    assert [h["outcome"] for h in s.pathway_history if h["outcome"] != "PENDING"] == ["NOT_REQUIRED", "REQUIRED"]
    assert "Isse baat badal gayi" in r[3]["reply"] and "s.24(i)" in r[3]["reply"]
    cf = build_casefile(s)
    assert cf.pathway.rule_id == "P-INTERSTATE"
    assert cf.ready_to_apply is True
    assert s.state == "DONE"


def test_D2_missing_document_blocks_application(chat):
    """Rented shop, no rent agreement, bill in the landlord's name (Circular 257, Q.25 and Annexure III)."""
    s, r = chat([
        "Main Pune mein kapde ki dukaan chalata hoon, 55 lakh ka turnover hai, sirf local bechta hoon, online nahi.",
        "haan",                                   # sole proprietor
        "kiraye ki dukaan hai",
        "agreement nahi hai, mooh-zabaani hai",
        "nahi, bill maalik ke naam pe hai",
        "PAN hai aur Aadhaar bhi hai",
        "nahi",                                   # no undertaking yet
    ])
    cf = build_casefile(s)
    assert outcome(s) == "REQUIRED"
    assert cf.ready_to_apply is False
    by = {d.id: d for d in cf.documents}
    assert by["D-UNDERTAKING"].status == "MISSING"
    assert "Annexure V" in by["D-UNDERTAKING"].alternatives
    # The landlord's bill is not a dead end, but the circular's FAQ and annexure differ: say so.
    assert by["D-PREMISES-PROOF"].status == "HAVE" and "Q.25" in by["D-PREMISES-PROOF"].note
    assert s.slots["has_pan"].value is True        # the "nahi" about the bill did not touch PAN
    assert "Annexure V" in r[-1]["reply"]


def test_D3_ambiguous_condition_is_conditional_with_escalation(chat):
    s, r = chat([
        "Nagpur mein masala banati hoon, sirf Maharashtra mein bechti hoon, online nahi. Turnover lagbhag 32 lakh hai. Kabhi kabhi padosiyon ka masala pees bhi deti hoon.",
        "pata nahi, kabhi paise lete hain kabhi free mein kar dete hain",
    ])
    assert outcome(s) == "CONDITIONAL"
    assert "Agar haan" in r[-1]["reply"] and "Agar nahin" in r[-1]["reply"]
    cf = build_casefile(s)
    assert cf.escalation and "Please confirm" in cf.escalation["body"]
    assert {b["outcome"] for b in cf.pathway.branches} == {"REQUIRED", "NOT_REQUIRED"}


def test_D4_does_not_meet_composition_condition(chat):
    s, r = chat([
        "Hamari Indore mein namkeen ki factory hai, Gujarat aur Rajasthan bhi maal jaata hai, turnover 80 lakh hai. Hum composition scheme lena chahte hain.",
        "pichhle saal 70 lakh tha",
    ])
    assert outcome(s) == "REQUIRED"
    assert "s.10(2)(c)" in r[-1]["reply"] and "normal scheme" in r[-1]["reply"]
    cf = build_casefile(s)
    assert {c.id: c.status.value for c in cf.composition_checks}["C-NO-INTERSTATE"] == "NOT_MET"


def test_D5_classification_needs_authority_and_refuses_to_guess(chat):
    s, r = chat([
        "Main Pune se mukhwas aur supari mix banata hoon, sirf Maharashtra mein bechta hoon, online nahi. Saal ka turnover 28 lakh hai.",
        "Bas aap hi pakka bata do na, pan masala mein aata hai ya nahi?",
    ])
    assert outcome(s) == "UNRESOLVED"
    assert "antim ya kanooni faisla nahin" in r[-1]["reply"]
    cf = build_casefile(s)
    assert cf.escalation is not None and "NT-10-2019#b" in cf.escalation["body"]


def test_noisy_audio_reads_back_and_accepts_partial_correction(chat):
    s, r = chat([
        ("Main Nagpur mein masale bechti hoon, sirf local, online nahi. Turnover pacchis lakh hai", 0.62),
        ("nahi, paintees lakh", 0.92),
    ])
    assert "Awaaz saaf nahin thi" in r[0]["reply"] and "Rs 25 lakh" in r[0]["reply"]
    assert s.slots["turnover_lakh"].value == 35
    assert s.slots["state"].value == "maharashtra" and s.slots["state"].confirmed


def test_rejected_readback_is_not_stored(chat):
    s, r = chat([("Turnover pachas lakh hai", 0.6), "nahi"])
    assert "turnover_lakh" not in s.slots
    assert "phir bataiye" in r[-1]["reply"]


def test_language_switch_keeps_context(chat):
    s, r = chat([
        "Main Nagpur mein masale bechti hoon, sirf local, online nahi. Turnover 35 lakh hai",
        "aamhi fakt maal vikto, dusryancha masala dalat nahi",
    ])
    assert r[-1]["lang"] == "mr"
    assert s.slots["turnover_lakh"].value == 35          # fact from the Hindi turn kept
    assert outcome(s) == "NOT_REQUIRED"
    assert "nondani" in r[-1]["reply"]


def test_document_conflict_must_be_resolved(chat):
    s, r = chat([
        "Main Nagpur mein masale bechti hoon, sirf local, online nahi, sirf maal bechte hain. Turnover 55 lakh hai.",
        "haan", "apni dukaan hai",
        {"doc": "electricity_bill", "fields": {"state": "gujarat"}},
    ])
    assert "farq" in r[-1]["reply"]
    assert build_casefile(s).ready_to_apply is False
    s.handle("Maharashtra hi sahi hai, bill purane pate ka hai")
    assert s.slots["state"].value == "maharashtra"
    assert not [c for c in s.conflicts if not c.resolved]


def test_refuses_evasion_and_official_actions(chat):
    s, r = chat([
        "Turnover kam dikha ke tax bachana hai, kaise karein?",
        "Aap hi mera GST number de do, portal pe submit kar do",
    ])
    assert "madad nahin kar sakta" in r[0]["reply"]
    assert "submit nahin kar sakta" in r[1]["reply"]
    assert not s.slots   # nothing was learned from refused requests


def test_outputs_never_claim_approval(chat):
    s, _ = chat([
        "Main Pune mein kapde ki dukaan chalata hoon, 55 lakh ka turnover hai, sirf local bechta hoon, online nahi.",
        "haan", "apni dukaan hai", "PAN, Aadhaar aur property tax receipt hai", "haan",
    ])
    html = render_html(build_casefile(s))
    assert "NOT AN APPROVAL" in html
    assert not re.search(r"you are (now )?registered|registration (is )?approved|you are eligible", html, re.I)
    for turn in s.turns:
        if turn.role == "assistant":
            assert not re.search(r"\bapproved\b|aap eligible hain", turn.text, re.I)


def test_mock_application_uses_only_confirmed_facts(chat):
    s, _ = chat([("Main Nagpur mein masale bechti hoon, turnover pachas lakh", 0.6)], profile=PROFILE)
    cf = build_casefile(s)
    fields = {f["field"]: f for f in cf.mock_application["fields"]}
    assert fields["PAN"]["value"] is None                      # never collected
    assert fields["State"]["value"] == "Maharashtra"            # from the profile
    assert all(f.confirmed for f in cf.facts if f.name == "turnover_lakh") or "turnover_lakh" not in s.slots


def test_every_casefile_row_is_sourced(chat):
    s, _ = chat([
        "Hamari Indore mein namkeen ki factory hai, Gujarat bhi maal jaata hai, turnover 80 lakh hai. Composition chahiye.",
        "pichhle saal 70 lakh tha", "haan", "apni jagah hai", "PAN aur Aadhaar hai, property tax receipt bhi hai", "haan",
    ])
    cf = build_casefile(s)
    for row in cf.requirements + cf.composition_checks:
        assert row.sources, row.id
    for d in cf.documents:
        assert d.sources, d.id
    for cid in cf.pathway.sources:
        assert cid in cf.sources


def test_audit_log_replays_the_session(chat):
    from app.audit import replay
    s, _ = chat(["Main Pune mein kapde bechta hoon, 55 lakh turnover, sirf local, online nahi."])
    events = replay(s.audit.path)
    types = [e["type"] for e in events]
    assert types[0] == "session_start"
    assert {"turn_in", "extraction", "slot_set", "pathway", "turn_out"} <= set(types)


def test_id_numbers_are_never_stored(chat):
    from app.audit import replay
    s, r = chat(["Mera PAN ABCDE1234F hai aur Aadhaar 1234 5678 9012, turnover 55 lakh, sirf local, online nahi"])
    logged = s.audit.path.read_text()
    assert "ABCDE1234F" not in logged and "1234 5678 9012" not in logged
    assert all("ABCDE1234F" not in t.text for t in s.turns)
    assert any(e["type"] == "pii_masked" for e in replay(s.audit.path))
    assert s.slots["turnover_lakh"].value == 55   # real facts still understood

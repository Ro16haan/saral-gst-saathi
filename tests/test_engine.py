"""Unit tests for the deterministic rules engine (no dialogue, no NLU)."""
import pytest

from app.logic import UNCLEAR, evaluate

BASE = {"interstate_supply": False, "sells_online": False, "state": "maharashtra"}


def test_every_rule_cites_a_real_source(rules):
    # RuleSet() raises on load if any rule cites a chunk that is not in the pack.
    assert rules.version
    for r in rules.data["pathway_rules"]:
        assert r["sources"], r["id"]


def test_kleene_logic():
    assert evaluate({"all": [{"true": "a"}, {"true": "b"}]}, {"a": True}) is None
    assert evaluate({"all": [{"true": "a"}, {"true": "b"}]}, {"a": False}) is False
    assert evaluate({"any": [{"true": "a"}, {"true": "b"}]}, {"b": True}) is True
    assert evaluate({"eq": ["x", UNCLEAR]}, {"x": UNCLEAR}) is True
    assert evaluate({"true": "x"}, {"x": UNCLEAR}) is None


@pytest.mark.parametrize("facts,outcome,rule", [
    ({"interstate_supply": True}, "REQUIRED", "P-INTERSTATE"),
    ({**BASE, "sells_online": True, "online_multi_state": True}, "REQUIRED", "P-ONLINE-MULTI"),
    ({**BASE, "turnover_lakh": 45}, "REQUIRED", "P-ABOVE-40"),
    ({**BASE, "turnover_lakh": 18}, "NOT_REQUIRED", "P-UPTO-20"),
    ({**BASE, "turnover_lakh": 30, "goods_only": True, "special_goods": False}, "NOT_REQUIRED", "P-MID-GOODS-40"),
    ({**BASE, "turnover_lakh": 30, "goods_only": False, "special_goods": False}, "REQUIRED", "P-MID-SERVICES"),
    ({**BASE, "turnover_lakh": 30, "special_goods": True}, "REQUIRED", "P-MID-SPECIAL-GOODS"),
    ({**BASE, "state": "telangana", "turnover_lakh": 30, "special_goods": False}, "REQUIRED", "P-MID-STATE-EXCLUDED"),
    ({**BASE, "turnover_lakh": 30, "special_goods": UNCLEAR}, "UNRESOLVED", "P-MID-CLASSIFICATION"),
    ({**BASE, "state": "manipur", "turnover_lakh": 5}, "UNRESOLVED", "P-SPECIAL-STATE"),
])
def test_pathway_table(rules, facts, outcome, rule):
    p = rules.pathway(facts)
    assert (p.outcome.value, p.rule_id) == (outcome, rule)


def test_unclear_fact_gives_conditional_with_both_branches(rules):
    p = rules.pathway({**BASE, "turnover_lakh": 30, "special_goods": False, "goods_only": UNCLEAR})
    assert p.outcome.value == "CONDITIONAL"
    assert {b["outcome"] for b in p.branches} == {"REQUIRED", "NOT_REQUIRED"}


def test_unclear_does_not_matter_when_both_branches_agree(rules):
    p = rules.pathway({**BASE, "turnover_lakh": 60, "goods_only": UNCLEAR})
    assert p.outcome.value == "REQUIRED"


def test_asks_only_the_fact_that_decides(rules):
    # Above Rs 40 lakh: goods-only and product questions are irrelevant, never asked.
    p = rules.pathway({**BASE, "turnover_lakh": 45})
    assert p.ask == []
    # Inter-State unknown and turnover high: both give REQUIRED, so no question needed.
    p = rules.pathway({"sells_online": False, "state": "maharashtra", "turnover_lakh": 45})
    assert p.outcome.value == "REQUIRED"
    # Low turnover but online status unknown: that changes the answer, so it is asked.
    p = rules.pathway({"interstate_supply": False, "state": "maharashtra", "turnover_lakh": 10})
    assert p.ask == ["sells_online"]


def test_composition_not_met_for_interstate(rules):
    checks = rules.composition({"wants_composition": True, "interstate_supply": True, "prev_turnover_lakh": 70})
    by = {c.id: c.status.value for c in checks}
    assert by == {"C-NO-INTERSTATE": "NOT_MET", "C-TURNOVER-LIMIT": "MET"}


def test_rented_without_agreement_documents(rules):
    """Circular 257: no rent agreement -> undertaking (Annexure V) plus one proof of premises."""
    facts = {"premises": "rented", "rent_agreement": False, "has_premises_bill": True,
             "bill_in_own_name": False, "has_pan": True}
    items, need = rules.documents(facts, "REQUIRED")
    by = {d.id: d for d in items}
    assert by["D-UNDERTAKING"].status == "UNKNOWN"
    assert by["D-PREMISES-PROOF"].status == "HAVE" and by["D-PREMISES-PROOF"].note
    assert "D-RENT-AGREEMENT" not in by


def test_registered_agreement_needs_nothing_from_landlord(rules):
    facts = {"premises": "rented", "rent_agreement": True, "rent_agreement_registered": True}
    items, _ = rules.documents(facts, "REQUIRED")
    assert "D-LANDLORD-OWNERSHIP" not in {d.id for d in items}

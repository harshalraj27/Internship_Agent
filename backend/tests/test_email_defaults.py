"""Phase 4 email defaults (SYNTHETIC): subject pattern, required claim, tag rules."""

from __future__ import annotations

from ia.outreach import defaults

from .test_email_validator import S_CONN, S_FACT, errs, inp, out

PAGE = {"text": "Acme builds search for small teams.", "kind": "company_fact", "page_id": 1,
        "page_quote": "Acme builds search for small teams"}  # fmt: skip


def first(**kw):
    from ia.core.ai.schemas import ComposePage

    return inp(kind="speculative", jd_text=None, role_title=None,
               pages=[ComposePage(page_id=1, url="https://acme.example", text=PAGE["text"])],
               subject_prefix="Summer 2027 intern: ", subject_suffix=" (IIT Roorkee)",
               **kw)  # fmt: skip


def test_subject_pattern_and_its_number_is_allowed():
    good = out(PAGE, S_CONN, S_FACT, subject="Summer 2027 intern: search at Acme (IIT Roorkee)")
    assert errs(good, first()) == []  # "2027" is the owner's fixed prefix, not a claim
    bad = out(PAGE, S_CONN, S_FACT, subject="Internship at Acme")
    assert any("subject must be" in e for e in errs(bad, first()))


def test_required_claim_must_be_cited_when_present():
    o = out(PAGE, S_CONN, S_FACT, subject="Summer 2027 intern: search at Acme (IIT Roorkee)")
    assert any("cite C-R-001" in e for e in errs(o, first(required_claim_ids=["C-R-001"])))
    assert errs(o, first(required_claim_ids=["C-NOT-IN-TASK"])) == []  # not confirmed: no rule


def test_tag_rules_pick_first_matching_rule():
    rules = [{"project": "fv", "terms": ["rag", "search"]}, {"project": "dbg", "terms": ["ai"]}]
    assert defaults.pick(rules, "project", "voice ai for search teams") == ("fv", "search")
    assert defaults.pick(rules, "project", "retail") == (None, None)  # "ai" inside a word

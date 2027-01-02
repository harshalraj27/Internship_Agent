"""Selection and the fixed shape of speculative emails (decision 038), on SYNTHETIC data."""

from __future__ import annotations

import json

import pytest
import yaml
from sqlalchemy import delete

from ia.core.ai.schemas import EmailSelection
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import Claim, CompanyPage, DiscoveredCompany, EvidenceSource, Project
from ia.outreach import compose, queue, selection, validate
from ia.outreach.compose import EmailComposeOutput
from ia.profile import claims as ledger

from .test_outreach import add_pat, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

COMPOSE = {
    "required_claims": [], "subject_prefix": "Any opportunities at ", "subject_suffix": "?",
    "lead_project": [{"project": "widget-tracker", "terms": ["agent"]},
                     {"project": "second", "terms": ["search", "document"]}],
    "selection": {
        "areas": [{"phrase": "backend and LLM systems", "claims": ["C-W-001"],
                   "terms": ["agent", "search", "llm"]},
                  {"phrase": "backend and ML", "claims": ["C-W-001"], "terms": ["robotics"]}],
        "default": {"area": "backend and ML", "projects": ["widget-tracker", "second"],
                    "mention_current": True},
        "project_lines": {
            "widget-tracker": {"text": "A tool that tracks widgets.", "claims": ["C-W-001"]},
            "second": {"text": "A tool that finds documents.", "claims": ["C-2-001"]}},
        "current": {"claims": [], "terms": ["llm"]},
        "lines": yaml.safe_load((REPO_ROOT / "config" / "discovery.yaml").read_text(
            encoding="utf-8"))["compose"]["selection"]["lines"],
    },
}  # fmt: skip


@pytest.fixture
def world(env):  # noqa: F811
    (env.config_dir / "discovery.yaml").write_text(yaml.safe_dump({"compose": COMPOSE}),
                                                   encoding="utf-8")  # fmt: skip
    with session_scope(env) as s:
        for pid, name in (("widget-tracker", "Widget Tracker"), ("second", "Second")):
            s.merge(Project(id=pid, name=name, status="completed", kind="project",
                            entry_json="{}", entry_hash="h"))  # fmt: skip
        src = EvidenceSource(kind="test", ref="test:2", path="x", content_hash="h")
        s.add(src)
        s.flush()
        for cid, text in (("C-2-001", "Built a tool that finds documents."),
                          ("C-2-002", "Currently building an LLM router.")):
            s.add(Claim(id=cid, project_id="second", kind="project", text=text, status="CONFIRMED",
                        source_id=src.id, source_ref="test:2", source_quote="S"))  # fmt: skip
        s.add(DiscoveredCompany(company_id="delta", source="yc_oss", location_bucket="INDIA",
                                one_liner="Search agents for documents", tags_json='["LLM"]',
                                yc_page="https://yc.test/delta"))  # fmt: skip
    return env


def pick(cfg, company="delta", **current):
    c = json.loads(json.dumps(COMPOSE))
    c["selection"]["current"].update(current)
    with session_scope(cfg) as s:
        return selection.choose(s, c, company)


def test_enough_facts_choose_area_and_order_with_sources(world):
    sel = pick(world)
    assert (sel.confidence, sel.area_phrase) == ("high", "backend and LLM systems")
    assert sel.lead_projects == ["second", "widget-tracker"]  # search + document beat agent
    assert "https://yc.test/delta" in sel.rationale and all(f.source for f in sel.facts)


def test_thin_company_gets_the_default(world):
    sel = pick(world, company="nobody")
    assert (sel.confidence, sel.area_phrase) == ("low", "backend and ML")
    assert sel.lead_projects == ["widget-tracker", "second"] and sel.facts == []


def test_current_project_needs_a_confirmed_claim(world):
    sel = pick(world)
    assert not sel.mention_current and "no confirmed claim" in sel.rationale
    assert pick(world, claims=["C-2-002"]).mention_current
    assert not pick(world, claims=["C-NOPE"]).mention_current


def task(cfg, pages=False):
    """Without `pages` the company has no stored page, so it gets the fixed shape (042)."""
    with session_scope(cfg) as s:
        if not pages:
            s.execute(delete(CompanyPage).where(CompanyPage.company_id == "delta"))
        c = add_pat(s, "dee@delta.test", "Dee Lee", "delta")
        o = queue.queue(s, cfg, contact_id=c.id, kind="speculative")
        return compose.build_input(s, cfg, o)


def email(inp):
    return {"subject": f"Any opportunities at {inp.company}?",
            "sentences": [s.model_dump() for s in inp.shape]}  # fmt: skip


def check(inp, raw):
    return validate.check(inp, EmailComposeOutput.model_validate(raw))


def test_the_copied_shape_passes_and_renders(world):
    inp = task(world)
    assert inp.pages == [] and inp.selection and inp.word_limit == 80
    raw = email(inp)
    assert check(inp, raw) == []
    out = EmailComposeOutput.model_validate(raw)
    body = compose.render_body("Dee and Lou", out.sentences, None, "speculative")
    assert body.startswith("Hi Dee,\n\nI'm Harshal")
    assert "I've built:\n- A tool that finds documents.\n- A tool that tracks widgets." in body


def test_the_current_project_line_appears_when_selected(world):
    c = json.loads(json.dumps(COMPOSE))
    c["selection"]["current"]["claims"] = ["C-2-002"]
    with session_scope(world) as s:
        lines = selection.shape(c, selection.choose(s, c, "delta"))
    assert [x.claim_ids for x in lines if "currently building" in x.text] == [["C-2-002"]]


@pytest.mark.parametrize(
    "line",
    ["- A search tool like the one COMPANY needs.",
     "- A tool that finds documents, similar to your product."],
)  # fmt: skip
def test_a_changed_line_is_an_error_and_company_claims_are_named(world, line):
    inp = task(world)
    raw = email(inp)
    raw["sentences"][3]["text"] = line.replace("COMPANY", inp.company)
    e = check(inp, raw)
    assert any("exactly the task's" in x for x in e) and any("about the company" in x for x in e)
    raw["sentences"][3]["text"] = "- A tool that finds papers."
    assert any("exactly the task's" in x for x in check(inp, raw))


def test_ask_position_and_subject(world):
    inp = task(world)
    raw = email(inp)
    raw["sentences"].insert(4, raw["sentences"].pop(1))
    assert any("first two sentences" in e for e in check(inp, raw))
    assert any("subject must be" in x for x in check(inp, {**email(inp), "subject": "Hello"}))


def test_a_line_whose_claim_is_no_longer_confirmed_fails(world):
    inp = task(world)
    inp.claims = [c for c in inp.claims if c.id != "C-2-001"]
    assert any("not confirmed: ['C-2-001']" in e for e in check(inp, email(inp)))


def test_only_the_three_approved_areas():
    cfg = yaml.safe_load((REPO_ROOT / "config" / "discovery.yaml").read_text(encoding="utf-8"))
    areas = [a["phrase"] for a in cfg["compose"]["selection"]["areas"]]
    allowed = EmailSelection.model_fields["area_phrase"].annotation.__args__
    assert sorted(areas) == sorted(allowed)
    known = [("tag: Infrastructure", "x"), ("tag: AIOps", "x")]
    best = max(cfg["compose"]["selection"]["areas"],
               key=lambda a: len(selection.matches(a["terms"], known)))  # fmt: skip
    assert best["phrase"] == "ML systems and infrastructure"


def test_owner_statement_about_a_project(world):
    with session_scope(world) as s:
        s.get(Project, "second").status = "in_progress"
        c = ledger.attest(s, world, "project", "Currently building a router.", project_id="second")
        assert (c.project_id, c.status, c.qualifier) == ("second", "PROPOSED", "in_progress")
        for kind, pid in (("project", None), ("availability", "second"), ("project", "nope")):
            with pytest.raises(ledger.LedgerError):
                ledger.attest(s, world, kind, "Text.", project_id=pid)


def test_a_company_with_a_page_gets_its_own_email(world):
    """Decision 042: written from the page, with fixed last lines."""
    quote = "Every answer links to the paragraph it came from"
    with session_scope(world) as s:
        s.add(CompanyPage(company_id="delta", url="https://delta.test", kind="product",
                          status="generic", text=f"{quote}. " * 10,
                          content_hash="h"))  # fmt: skip
    inp = task(world, pages=True)
    assert inp.shape == [] and [x.text for x in inp.closing] == [
        "Code's here: github.com/harshalraj27", "Resume attached. Thanks!"]
    own = [{"text": "You link every answer to its paragraph.", "kind": "company_fact",
            "page_id": inp.pages[-1].page_id, "page_quote": quote},
           {"text": "I built a tool that finds documents.", "kind": "candidate_fact",
            "claim_ids": ["C-2-001"]},
           {"text": "Would you take an intern?", "kind": "connective"}]  # fmt: skip
    end = [x.model_dump() for x in inp.closing]
    raw = {"subject": f"Any opportunities at {inp.company}?", "sentences": own + end}
    assert check(inp, raw) == []
    assert any("closing" in e for e in check(inp, raw | {"sentences": own}))
    assert any("question" in e for e in check(inp, raw | {"sentences": own[:2] + end}))
    own[0]["page_quote"] = "Something the page never says"
    assert any("verbatim" in e for e in check(inp, raw | {"sentences": own + end}))

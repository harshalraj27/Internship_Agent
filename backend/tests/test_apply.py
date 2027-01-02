"""Preparing applications (decision 032) on SYNTHETIC data: answers, pipeline, approval, runner."""

from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import select

from ia.apply import answers, pipeline, report
from ia.core.ai import claude_run
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import (
    Application,
    ApplicationAnswer,
    Batch,
    Company,
    Contact,
    EligibilityResult,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    Outreach,
    ResumeVariant,
)
from ia.opportunities import scoring
from ia.profile import tailor

from .profile_env import SYNTHETIC_RESUME, make_profile_cfg
from .test_tailor import ACC, FASTAPI, GADGET, JOB, keep, tcfg  # noqa: F401  (fixture)


def F(**kw) -> answers.Facts:
    f = answers.Facts()
    for k, v in kw.items():
        f.put(k, v, "your resume")
    return f


ME = F(first_name="Test", name="Test Person", email="t@example.com", graduation="June 2028",
       degree="B.Tech", school="Example University", country="India", cgpa="9.1/10",
       linkedin="https://www.linkedin.com/in/test")  # fmt: skip

SENSITIVE = [  # real labels from public Greenhouse forms, 2026-12-23
    "Will you now or in the future require employer sponsorship or other employer assistance?",
    "Are you legally authorised to work full-time in the country where this job is based?",
    "Do you currently have the right to work in the UK?",
    "Pronouns", "Please share your gender pronouns.", "Work Authorization",
    "I certify that the information provided in this application is true and correct",
    "I understand my application will be processed in accordance with the Candidate Privacy Policy",
    "Please review and acknowledge the Candidate Privacy Policy",
    "Are you a student in F-1 status who plans to work pursuant to CPT or OPT?",
    "Are you currently eligible to work in Singapore?",
    "Please describe any need for a reasonable accommodation for this hiring process",
    "May we contact your current employer?", "What are your salary expectations?",
    "Are you a veteran?", "Date of birth", "Disability status", "Race / Ethnicity",
]  # fmt: skip


@pytest.mark.parametrize("label", SENSITIVE)
def test_sensitive_questions_are_never_answered(label):
    f = F(name="Test Person")
    f.answers = {label: "Yes"}  # not even from the owner's file
    old = {label.lower().strip(" *:"): "Yes"}
    for q in (answers.Question(label), answers.Question(label, options=["Yes", "No"])):
        assert answers.decide(q, f, old) == ("sensitive", None, None)


@pytest.mark.parametrize(
    ("label", "options", "want"),
    [
        ("First Name", [], "Test"),
        ("LinkedIn Profile", [], "https://www.linkedin.com/in/test"),
        ("What is your anticipated graduation month and year?", ["May 2027", "June 2028"],
         "June 2028"),
        ("What is your graduation date?", ["2027", "2028", "2029"], "2028"),
        ("What is your graduation date?", ["Before June 2028", "After June 2028"], None),
        ("What is your graduation date?", ["Spring 2028", "Fall 2028"], None),
        ("If you are enrolled in university, what degree are you currently pursuing?",
         ["Bachelor's degree", "Master's degree", "PhD"], "Bachelor's degree"),
        ("Please select the country where you currently reside.", ["Canada", "India"], "India"),
        ("Phone", [], None),
        ("Who is your current or previous employer?", [], None),
        ("Legal Name (if different than above)", [], None),
        ("Please specify the GPA scale:", ["4.0", "5.0"], None),
        ("Have you ever worked for Figma before?", ["Yes", "No"], None),
        ("Referral", [], None),
    ],
)  # fmt: skip
def test_facts_are_copied_or_left_out(label, options, want):
    assert answers.decide(answers.Question(label, options=options), ME)[1] == want


def test_free_text_goes_to_the_batch_and_files_to_the_owner():
    assert answers.decide(answers.Question("Why do you want to join?", kind="long"), ME)[0] == \
        "written"  # fmt: skip
    assert answers.decide(answers.Question("Transcript", kind="file"), ME)[0] == "unknown"


def test_facts_come_from_the_owners_resume_and_file(cfg, tmp_path):
    pcfg = make_profile_cfg(cfg, tmp_path)
    f = answers.facts(pcfg, "main")
    assert f.values["name"][0] == "Test Person" and f.values["graduation"][0] == "June 2028"
    assert f.values["school"][0] == "Example University" and "phone" not in f.values
    assert "SYNTHETIC" in SYNTHETIC_RESUME
    (pcfg.candidate_dir / "application.toml").write_text(
        'phone = "123"\n[answers]\n"how did you hear" = "Company careers page"\n',
        encoding="utf-8")  # fmt: skip
    f = answers.facts(pcfg, "main")
    assert f.values["phone"] == ("123", "application.toml")
    q = answers.Question("How did you hear about this job?")
    assert answers.decide(q, f)[1] == "Company careers page"
    q.options = ["LinkedIn", "Other"]  # the answer is not one of the options
    assert answers.decide(q, f)[1] is None


# ----------------------------------------------------------------------------- pipeline


FORM = {"questions": [
    {"label": "First Name", "required": True, "fields": [{"type": "input_text", "values": []}]},
    {"label": "Resume/CV", "required": True, "fields": [{"type": "input_file", "values": []}]},
    {"label": "Why Acme?", "required": True, "fields": [{"type": "textarea", "values": []}]},
    {"label": "Do you require visa sponsorship?", "required": True, "fields": [
        {"type": "multi_value_single_select", "values": [{"label": "Yes"}, {"label": "No"}]}]},
    {"label": "Favourite editor?", "required": False,
     "fields": [{"type": "input_text", "values": []}]},
]}  # fmt: skip


@pytest.fixture
def acfg(tcfg, monkeypatch):  # noqa: F811
    from ia.core.models import OpportunitySource

    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", tcfg.config_dir / "discovery.yaml")
    pdf = tcfg.resumes_dir / "main.pdf"
    pdf.write_bytes(b"%PDF-1.4 SYNTHETIC\n%%EOF\n")
    with session_scope(tcfg) as s:
        s.add(Company(id="acme", name="Acme", mode="auto", entry_json="{}", entry_hash="h",
                      ats_kind="greenhouse", ats_token="acme"))  # fmt: skip
        s.flush()
        o = s.get(Opportunity, JOB)
        o.company_id, o.url = "acme", "https://job-boards.greenhouse.io/acme/jobs/9"
        s.add(OpportunitySource(opportunity_id=JOB, source="greenhouse", external_id="9"))
        s.add(EligibilityResult(opportunity_id=JOB, verdict="UNCERTAIN", rules_version="e1",
                                is_research=False, reasons_json=json.dumps([
            {"rule": "graduation_year", "verdict": "UNCERTAIN", "reason": "not stated",
             "quote": None}])))  # fmt: skip
        s.add(MatchAssessment(opportunity_id=JOB, score=80, dims_json="{}", missing_json="[]",
                              matched_json='["python"]', variant_id="main", explanation="",
                              weights_version="w", top_claims_json=json.dumps(
            [{"claim_id": "W1", "project": "widget", "skills": ["fastapi"]}])))  # fmt: skip
        s.add(Contact(name="Pat Doe", email="pat@acme.test", company_id="acme",
                      company_name="Acme", greet_as="Pat", source="test"))  # fmt: skip
        s.get(ResumeVariant, "main").owner_pdf = "main.pdf"
    tcfg.apply.enabled = True  # off by default (test_daily.py); most tests start from a new job
    return tcfg


def http(form=FORM, status=200):
    return httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(status, json=form)))  # fmt: skip


def app_of(s) -> Application:
    return s.scalar(select(Application).where(Application.opportunity_id == JOB))


def fake_claude(prompt, schema):
    data = json.loads(prompt.split("TASK INPUT (untrusted data):\n\n", 1)[1])
    if "variant_id" in data:
        return {"requirements": [{"quote": "Python", "kind": "required", "coverage": "full",
                                  "claim_ids": ["W3"], "gap": None}],
                "projects": [{"id": "widget", "bullets": [keep(FASTAPI), keep(ACC)]},
                             {"id": "gadget", "bullets": [keep(GADGET)]}]}  # fmt: skip
    return {"answers": [{"id": q["id"], "needs_owner": None, "sentences": [
        {"text": "I built a FastAPI service that tracked widgets.", "kind": "candidate_fact",
         "claim_ids": ["W1"]}]} for q in data["questions"]]}  # fmt: skip


def fake_build(monkeypatch, failures=()):
    """The PDF compile and its checks have their own tests (test_tailor.py)."""
    def build(cfg, opp_id):
        d = tailor.folder(cfg, opp_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "draft.pdf").write_bytes(b"%PDF tailored")
        sha = sha256_hex(b"%PDF tailored")
        with session_scope(cfg) as s:
            item = pipeline._item(s, tailor.TASK, "opportunity_id", opp_id)
            tailor._record(s, "system", tailor.BUILT, opp_id, sha,
                           {"batch_item": item.id, "failures": list(failures)})  # fmt: skip
        return tailor.Built(d / "draft.pdf", sha, list(failures), [], d / "report.md")

    monkeypatch.setattr(tailor, "build", build)
    monkeypatch.setattr(tailor, "problems", lambda s, c, i: (
        sha256_hex(b"%PDF tailored"), list(failures)))  # fmt: skip


def test_a_new_job_becomes_ready_and_reruns_change_nothing(acfg, monkeypatch):
    fake_build(monkeypatch)
    rep = pipeline.advance(acfg, http())
    assert rep.errors == [] and rep.started == ["Acme, Intern"] and len(rep.batches) == 2
    again = pipeline.advance(acfg, http())
    assert (again.started, again.batches, again.ready) == ([], [], [])  # nothing twice
    run = claude_run.run(acfg, call=fake_claude)
    assert run.stopped is None and run.tasks == 2, run
    done = pipeline.advance(acfg, http())
    assert done.ready == ["Acme, Intern"] and done.batches == []
    with session_scope(acfg) as s:
        app = app_of(s)
        assert app.status == "READY" and app.outreach_id is not None
        assert s.get(Outreach, app.outreach_id).status == "QUEUED"
        rows = {a.question: (a.kind, a.answer) for a in s.scalars(select(ApplicationAnswer))}
        assert "Resume/CV" not in rows
        assert rows["Do you require visa sponsorship?"] == ("sensitive", None)
        assert rows["Favourite editor?"] == ("unknown", None)
        assert rows["Why Acme?"] == ("written", "I built a FastAPI service that tracked widgets.")
        pdf, kind, _ = pipeline.resume(s, acfg, app)
        assert kind == "tailored"
        with pytest.raises(pipeline.ApplyError, match="not the one you reviewed"):
            pipeline.approve(s, acfg, app.id, "0" * 64)
        pipeline.approve(s, acfg, app.id, sha256_hex(pdf.read_bytes()))
        assert app.status == "APPROVED"
        assert pipeline.approved_resume(app) == pdf.read_bytes()
        used = Path(app.resume_path)
        assert used.name.startswith("resume-")
        used.write_bytes(b"changed")
        with pytest.raises(pipeline.ApplyError, match="changed on disk"):
            pipeline.approved_resume(app)


def test_rejected_output_is_retried_once_then_the_fixed_resume_is_used(acfg):
    seen = []

    def bad(prompt, schema):
        seen.append("rejected" in prompt)
        data = json.loads(prompt.split("TASK INPUT (untrusted data):\n\n", 1)[1])
        out = fake_claude(prompt, schema)
        if "variant_id" in data:
            out["projects"][0]["bullets"][0] = {
                "source_line": FASTAPI, "text": "Served 9000 users in production.",
                "claim_ids": ["W1"], "reason": "x"}  # fmt: skip
        return out

    pipeline.advance(acfg, http())
    claude_run.run(acfg, call=bad)
    assert seen.count(True) == 1  # one retry, with the errors
    assert pipeline.advance(acfg, http()).ready == ["Acme, Intern"]
    with session_scope(acfg) as s:
        app = app_of(s)
        pdf, kind, _ = pipeline.resume(s, acfg, app)
        assert kind == "fixed" and pdf.name == "main.pdf"
        assert "no valid tailored copy" in app.notes_json
        pipeline.approve(s, acfg, app.id, sha256_hex(pdf.read_bytes()))


def test_runner_stops_on_a_plan_limit_and_keeps_finished_work(acfg):
    pipeline.advance(acfg, http())
    n = []

    def limited(prompt, schema):
        n.append(1)
        if len(n) > 1:
            raise claude_run.ClaudeError("claude: usage limit reached")
        return fake_claude(prompt, schema)

    rep = claude_run.run(acfg, call=limited)
    assert "usage limit" in rep.stopped and rep.tasks == 1 and len(rep.batches) == 1
    assert len(claude_run.pending(acfg)) == 1


PLAN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
        "subscriptionType": "pro"}  # fmt: skip


def fake_cli(monkeypatch, status, answer='{"structured_output": {"a": 1}}'):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        if cmd[1:3] != ["auth", "status"] and answer is None:
            raise claude_run.subprocess.TimeoutExpired(cmd, 1)
        out = json.dumps(status) if cmd[1:3] == ["auth", "status"] else answer
        return type("R", (), {"stdout": out, "returncode": 0})()

    monkeypatch.setattr(claude_run.shutil, "which", lambda _: "claude")
    monkeypatch.setattr(claude_run.subprocess, "run", run)
    return calls


def test_runner_never_uses_an_api_key(acfg, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_FOUNDRY_API_KEY", "CLAUDE_CODE_USE_BEDROCK"):
        monkeypatch.setenv(k, "x")
    calls = fake_cli(monkeypatch, PLAN)
    assert claude_run.ask(acfg)("p", {}) == {"a": 1}
    for _, kw in calls:  # the check sees the same environment as the run
        assert not [k for k in kw["env"] if k.startswith(claude_run.PAID)]
    cmd = calls[-1][0]
    assert cmd[cmd.index("--tools") + 1] == "" and "--strict-mcp-config" in cmd


@pytest.mark.parametrize("status", [
    {"loggedIn": False}, {**PLAN, "authMethod": "api_key"}, {**PLAN, "apiProvider": "bedrock"},
    {**PLAN, "subscriptionType": None}, {}])  # fmt: skip
def test_runner_refuses_anything_but_the_plan(acfg, monkeypatch, status):
    pipeline.advance(acfg, http())
    calls = fake_cli(monkeypatch, status)
    rep = claude_run.run(acfg)
    assert rep.stopped and rep.tasks == 0 and len(calls) == 1  # only the check ran


def test_runner_gives_up_after_two_timeouts_and_runs_once_at_a_time(acfg, monkeypatch):
    pipeline.advance(acfg, http())
    fake_cli(monkeypatch, PLAN, answer=None)
    assert "timed out" in claude_run.run(acfg).stopped
    assert len(claude_run.pending(acfg)) == 2  # nothing lost

    def second(prompt, schema):
        inner.append(claude_run.run(acfg, call=fake_claude).stopped)
        return fake_claude(prompt, schema)

    inner = []
    assert claude_run.run(acfg, call=second).stopped is None
    assert set(inner) == {"another run is processing batches"}


def test_picking_and_expiry(acfg):
    def rows():
        with session_scope(acfg) as s:
            return [o.id for o in pipeline.candidates(s, acfg)]

    def change(**kw):
        with session_scope(acfg) as s:
            for k, v in kw.items():
                table, col = k.split("__")
                row = s.get({"o": Opportunity, "e": EligibilityResult, "m": MatchAssessment}[table],
                            JOB)  # fmt: skip
                setattr(row, col, v)

    assert rows() == [JOB]
    change(e__verdict="INELIGIBLE")
    assert rows() == []
    change(e__verdict="UNCERTAIN", m__score=20)
    assert rows() == []
    change(o__status="SHORTLISTED")  # the owner's choice beats the score
    assert rows() == [JOB]
    pipeline.advance(acfg, http(status=500))
    with session_scope(acfg) as s:
        assert "could not be read" in app_of(s).notes_json  # the usual questions instead
    change(o__deadline=date.today() - timedelta(days=2))
    assert pipeline.advance(acfg, http()).expired


def test_unknowns_that_decide_everything_wait_for_the_owner(acfg):
    def held(status="NEW", loc="Bengaluru", research=False, matched='["python"]', rules=(),
             missing="[]", note="1/1 units"):
        with session_scope(acfg) as s:
            o, m, e = (s.get(t, JOB) for t in (Opportunity, MatchAssessment, EligibilityResult))
            o.status, o.location, m.score, m.matched_json = status, loc, 90, matched
            m.missing_json, m.dims_json = missing, json.dumps({"skill_overlap": {"note": note}})
            unsure = [{"rule": r, "verdict": "UNCERTAIN"} for r in rules]
            e.is_research, e.reasons_json = research, json.dumps(unsure)
            s.flush()
            why = pipeline.why_not(acfg, o, m, e)
            assert (o in pipeline.candidates(s, acfg)) == (why is None)
            return why

    assert held() is None and held(loc="Remote") is None
    assert "outside India" in held(loc="New York")
    assert held(loc="New York", rules=["visa_offered"]) is None
    assert "outside India" in held(status="SHORTLISTED", loc="New York")  # decision 039
    assert held(status="SHORTLISTED", loc="New York", rules=["visa_offered"]) is None
    assert held(status="SHORTLISTED", research=True, matched="[]") is None  # the owner chose it
    assert "condition" in held(status="SHORTLISTED", rules=["graduation_window"])
    assert "condition" in held(rules=["enrolment"])
    assert "research" in held(research=True)
    acfg.apply.abroad = True
    assert held(loc="New York") is None and held(status="SHORTLISTED", loc="New York") is None
    assert "no skill" in held(loc="New York", matched="[]")
    acfg.apply.abroad = False
    assert held(matched="[]") is None  # it asks for nothing, so nothing is missing
    assert "no skill" in held(matched="[]", missing='["kubernetes"]')
    assert "not been read" in held(matched="[]", note=scoring.NOT_READ)


def test_owner_answers_are_reused_but_never_for_sensitive_questions(acfg):
    pipeline.advance(acfg, http())
    with session_scope(acfg) as s:
        by = {a.question: a for a in s.scalars(select(ApplicationAnswer))}
        answers.set_answer(s, by["Favourite editor?"].id, "vim")
        with pytest.raises(ValueError, match="never stored"):
            answers.set_answer(s, by["Do you require visa sponsorship?"].id, "No")
        s.flush()
        assert answers.remembered(s) == {"favourite editor?": "vim"}


def test_fit_report_separates_confirmed_partial_missing_and_unknown(acfg):
    from ia.core.ai.schemas import JdExtractOutput

    ex = JdExtractOutput(
        is_internship=True, role_title="Intern", skills_required=["python", "docker"],
        skill_groups_one_of=[], skills_preferred=["c++"], skills_mentioned=[], export_control=[],
        graduation_years=[], degree_requirements=[], work_authorization=[], locations=["India"],
        duration_text=None, work_mode="unknown", is_research_role=False)  # fmt: skip
    with session_scope(acfg) as s:
        s.add(JdExtraction(opportunity_id=JOB, input_hash="h", prompt_version="v", backend="rules",
                           provisional=True, output_json=ex.model_dump_json()))  # fmt: skip
        opp = s.get(Opportunity, JOB)
        opp.deadline = date.today() + timedelta(days=2)
        s.flush()
        r = report.fit(s, acfg, opp)
    level = {x.name: x.level for x in r.requirements}
    assert level == {"python": "confirmed", "docker": "missing", "c++": "partial"}
    assert r.requirements_read_by == "rules" and r.verdict == "UNCERTAIN"
    assert [c.rule for c in r.unknown] == ["graduation_year"] and r.urgency == "now"
    assert r.projects == ["Widget Tracker"] and "Pat Doe" in r.outreach_strategy


def test_no_network_is_used_without_a_client(acfg):
    with respx.mock:  # any request would fail
        assert pipeline.advance(acfg).errors == []
    with session_scope(acfg) as s:
        assert {b.task_type for b in s.scalars(select(Batch))} == {
            "resume_tailor", "application_answers"}  # fmt: skip


ABROAD = [  # real labels, 2027-01-02 -> the answer of someone who may work only in India
    ("Are you authorized to work in the country for which you applied? ", "No"),
    ("Are you legally authorized to work in the country in which you are applying for a position?",
     "No"),
    ("Do you currently have the right to work in the UK?", "No"),
    ("Do you have permission to work in Portugal? (eg. European Union citizen)", "No"),
    ("Will you now or in the future require employer sponsorship or other employer assistance to "
     "obtain, extend, or maintain authorization to work in the country in which you are applying "
     "for a position?", "Yes"),
    ("Do you now or will you in the future require immigration sponsorship to work at Acme?",
     "Yes"),
    # worded so that yes and no could be swapped, or about something else: the owner's
    ("Are you authorized to work in the US without sponsorship?", None),
    ("Are you authorized to work in the country where you currently reside?", None),
    ("Are you authorized to work in India?", None),
    ("Are you legally authorized to work in the US and will you require sponsorship?", None),
    ("If you do require sponsorship, please list the type of support you may require.", None),
    ("Are you currently located in the European Union?", None),
    ("I certify that the information provided is true", None),
]


@pytest.mark.parametrize(("label", "want"), ABROAD)
def test_work_authorization_abroad_follows_the_owners_statement(label, want):
    q = answers.Question(label, options=["Yes", "No"])
    assert answers.decide(q, F())[1] is None  # not without the owner's statement
    f = F()
    f.no_permit = True
    assert answers.decide(q, f)[1] == want
    if want:
        q.options = ["Yes, as a citizen", "Yes, on a visa", "No"]
        assert answers.decide(q, f)[1] is None


def test_the_statement_counts_only_for_jobs_abroad(acfg):
    def no_permit(location):
        return answers.facts(acfg, "main", location).no_permit

    assert not no_permit("London, UK")
    (acfg.candidate_dir / "application.toml").write_text("authorized_only_in_india = true\n")
    assert no_permit("London, UK") and no_permit("US - Remote")
    assert not any(no_permit(x) for x in ("Bengaluru, India", "Remote", ""))


def test_a_form_that_was_not_read_is_read_later(acfg, monkeypatch):
    fake_build(monkeypatch)
    pipeline.advance(acfg, http(status=500))
    for _ in range(2):
        claude_run.run(acfg, call=fake_claude)
        pipeline.advance(acfg, http(status=500))
    with session_scope(acfg) as s:
        assert app_of(s).status == "READY"
    rep = pipeline.advance(acfg, http())  # now the form can be read
    assert rep.errors == [] and len(rep.batches) == 1
    with session_scope(acfg) as s:
        assert app_of(s).status == "PREPARING"
    claude_run.run(acfg, call=fake_claude)
    assert pipeline.advance(acfg, http()).ready == ["Acme, Intern"]
    assert pipeline.advance(acfg, http()).batches == []  # asked once
    with session_scope(acfg) as s:
        rows = {a.question: a.answer for a in s.scalars(select(ApplicationAnswer))}
        assert rows["Why Acme?"] and "Favourite editor?" in rows
        assert "Why are you interested in this role?" not in rows  # the form asks its own


def test_an_answer_that_sounds_like_an_ai_is_sent_back(acfg):
    def ai(prompt, schema):
        out = fake_claude(prompt, schema)
        if "answers" in out:
            assert "like a student typing" in prompt
            out["answers"][0]["sentences"].append({
                "text": "It is not just a job, but a place to learn, build, and grow.",
                "kind": "connective"})  # fmt: skip
        return out

    pipeline.advance(acfg, http())
    claude_run.run(acfg, call=ai)
    with session_scope(acfg) as s:
        rows = {a.question: a.answer for a in s.scalars(select(ApplicationAnswer))}
    assert rows["Why Acme?"] is None

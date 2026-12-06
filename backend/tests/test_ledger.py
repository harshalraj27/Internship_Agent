"""Claim ledger end to end on SYNTHETIC data: export -> batch rows -> PROPOSED -> owner confirm,
coverage, the self-attested group, edits, and the /profile API (incl. the owner-action guard)."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ia.api.app import create_app
from ia.core.ai import claude_batch
from ia.core.db import session_scope
from ia.core.models import AuditLog, Claim, ClaimSkill, Project
from ia.profile import claims as claims_mod
from ia.profile import projects as projects_mod
from ia.profile import variants, workflow
from tests.profile_env import make_profile_cfg

SHA = "b" * 40
README = "Widget Tracker (work in progress). FastAPI service. The suite has 42 tests."


@pytest.fixture
def pcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    folder = c.repos_dir / "someone__widget-tracker" / SHA
    (folder / "files").mkdir(parents=True)
    (folder / "files" / "README.md").write_text(README, encoding="utf-8")
    manifest = {
        "repo": "someone/widget-tracker",
        "sha": SHA,
        "tree_files": 1,
        "skipped": [],
        "selected": [
            {
                "path": "README.md",
                "size": len(README),
                "category": "doc",
                "reason": "readme/docs",
                "local": "files/README.md",
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with session_scope(c) as s:
        projects_mod.sync_db(s, c)
        s.get(Project, "widget-tracker").last_sha = SHA
        variants.ingest(s, c)
    return c


def run_batch(pcfg, project_id, claims):
    with session_scope(pcfg) as s:
        batch_id, _ = workflow.queue_extraction(s, pcfg, project_id)
    out = json.dumps({"task_id": "T001", "output": {"claims": claims}})
    (pcfg.batches_dir / batch_id / "outputs.jsonl").write_text(out + "\n", encoding="utf-8")
    with session_scope(pcfg) as s:
        report = claude_batch.import_batch(s, pcfg, batch_id)
    return batch_id, report


PROJECT_CLAIMS = [
    {
        "text": "Building a FastAPI service that tracks widgets (in progress).",
        "kind": "project",
        "qualifier": "in_progress",
        "source_id": "R",
        "source_quote": "Built a FastAPI service that tracked widgets",
        "skills": ["fastapi"],
        "resume_lines": [24],
    },
    {
        "text": "The widget service has a 42-test suite (in progress).",
        "kind": "project",
        "qualifier": "in_progress",
        "source_id": "S1",
        "source_quote": "The suite has 42 tests",
        "skills": [],
        "resume_lines": [24],
    },
]


def test_import_creates_proposed_claims_and_only_owner_confirms(pcfg):
    batch_id, report = run_batch(pcfg, "widget-tracker", PROJECT_CLAIMS)
    assert report.valid == 1 and report.batch_status == "IMPORTED"
    with session_scope(pcfg) as s:
        rows = list(s.scalars(select(Claim).order_by(Claim.id)))
        assert [(c.id, c.status) for c in rows] == [
            ("C-WIDGET-TRACKER-001", "PROPOSED"),
            ("C-WIDGET-TRACKER-002", "PROPOSED"),
        ]
        assert rows[0].source_ref.endswith(":L24")  # line reference into the resume
        assert rows[1].source_ref == f"github:someone/widget-tracker@{SHA}:README.md"
        proposers = set(s.scalars(select(AuditLog.actor).where(AuditLog.action == "claim_propose")))
        assert proposers == {"claude_batch"}

        cov = {r.line: r for r in claims_mod.coverage(s, "main")}
        assert cov[24].status == "UNMAPPED" and cov[25].status == "UNMAPPED"
        claims_mod.confirm(s, "C-WIDGET-TRACKER-001")
    with session_scope(pcfg) as s:
        cov = {r.line: r for r in claims_mod.coverage(s, "main")}
        assert cov[24].status == "NUMBERS_UNBACKED" and cov[24].uncovered_numbers == ["42"]
        claims_mod.confirm(s, "C-WIDGET-TRACKER-002")
        confirm_log = s.scalars(select(AuditLog).where(AuditLog.after == "CONFIRMED")).all()
        assert {a.actor for a in confirm_log} == {"owner"}
    with session_scope(pcfg) as s:
        cov = {r.line: r for r in claims_mod.coverage(s, "main")}
        assert cov[24].status == "OK" and cov[25].status == "UNMAPPED"
    # same input again is not re-queued
    with session_scope(pcfg) as s:
        assert workflow.queue_extraction(s, pcfg, "widget-tracker")[0] is None


def test_retag_adds_skills_only_when_quote_and_text_mention_them(pcfg):
    untagged = [
        {**PROJECT_CLAIMS[0], "skills": []},  # quote + text both say FastAPI
        # quote says FastAPI, text doesn't: must stay untagged
        {**PROJECT_CLAIMS[1], "source_quote": "FastAPI service. The suite has 42 tests"},
    ]
    _, report = run_batch(pcfg, "widget-tracker", untagged)
    assert report.valid == 1

    def tags(s, cid):
        return set(s.scalars(select(ClaimSkill.skill).where(ClaimSkill.claim_id == cid)))

    with session_scope(pcfg) as s:  # dry run writes nothing
        assert claims_mod.retag(s, pcfg, apply=False) == {"C-WIDGET-TRACKER-001": ["fastapi"]}
        assert tags(s, "C-WIDGET-TRACKER-001") == set()
    with session_scope(pcfg) as s:
        assert claims_mod.retag(s, pcfg, apply=True) == {"C-WIDGET-TRACKER-001": ["fastapi"]}
    with session_scope(pcfg) as s:
        assert tags(s, "C-WIDGET-TRACKER-001") == {"fastapi"}
        assert tags(s, "C-WIDGET-TRACKER-002") == set()
        log = s.scalars(select(AuditLog).where(AuditLog.action == "claim_retag")).all()
        assert [(a.actor, a.entity_id) for a in log] == [("system", "C-WIDGET-TRACKER-001")]
        assert claims_mod.retag(s, pcfg, apply=True) == {}  # idempotent


def test_retag_leaves_confirmed_claims_alone(pcfg):
    run_batch(pcfg, "widget-tracker", [{**PROJECT_CLAIMS[0], "skills": []}])
    with session_scope(pcfg) as s:
        claims_mod.confirm(s, "C-WIDGET-TRACKER-001")
    with session_scope(pcfg) as s:
        assert claims_mod.retag(s, pcfg, apply=True) == {}


def test_invalid_rows_create_no_claims(pcfg):
    bad = [{**PROJECT_CLAIMS[0], "text": "Built a FastAPI service for 7 teams."}]
    _, report = run_batch(pcfg, "widget-tracker", bad)
    assert report.invalid == 1
    with session_scope(pcfg) as s:
        assert s.scalars(select(Claim)).all() == []


def test_self_attested_group_and_edit_rules(pcfg):
    run_batch(
        pcfg,
        None,
        [
            {
                "text": "B.Tech in Testing, Example University, July 2024 - June 2028, "
                "CGPA 9.10/10.0",
                "kind": "education",
                "qualifier": None,
                "source_id": "R",
                "source_quote": "Example University | July 2024 – June 2028 | B.Tech in Testing | "
                "CGPA: 9.10/10.0",
                "skills": [],
                "resume_lines": [12],
            },
            {
                "text": "Ranked 12 among 300+ teams in a contest.",
                "kind": "achievement",
                "qualifier": None,
                "source_id": "R",
                "source_quote": "Ranked 12 among 300+ teams",
                "skills": [],
                "resume_lines": [31],
            },
            {
                "text": "Languages: Python, C",
                "kind": "skill",
                "qualifier": None,
                "source_id": "R",
                "source_quote": "Languages: Python, C",
                "skills": ["python", "c"],
                "resume_lines": [37],
            },
        ],
    )
    with session_scope(pcfg) as s:
        ids = claims_mod.confirm_group(s, "self-attested")
        assert ids == ["C-PROFILE-001", "C-PROFILE-002"]  # the skill claim is not in the group
        assert s.get(Claim, "C-PROFILE-003").status == "PROPOSED"
        with pytest.raises(claims_mod.LedgerError, match="numbers not in the source quote"):
            claims_mod.edit(s, pcfg, "C-PROFILE-002", "Ranked 2 among 300+ teams.")
        c = claims_mod.edit(s, pcfg, "C-PROFILE-002", "Ranked 12 of 300+ teams.")
        assert c.status == "PROPOSED"  # an edited confirmed claim must be re-confirmed


def test_api_evidence_returns_confirmed_only_and_guards_owner_actions(pcfg):
    run_batch(pcfg, "widget-tracker", PROJECT_CLAIMS)
    client = TestClient(create_app(pcfg), base_url="http://127.0.0.1:8000")
    assert client.get("/profile/evidence", params={"skill": "FastAPI"}).json() == []

    form = client.post("/profile/claims/C-WIDGET-TRACKER-001/confirm", data={"note": "x"})
    assert form.status_code == 415  # a cross-site form POST cannot confirm a claim
    evil = client.post(
        "/profile/claims/C-WIDGET-TRACKER-001/confirm",
        json={},
        headers={"Origin": "http://attacker.example"},
    )
    assert evil.status_code == 403
    ok = client.post(
        "/profile/claims/C-WIDGET-TRACKER-001/confirm",
        json={},
        headers={"Origin": "http://localhost:3000"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "CONFIRMED"

    ev = client.get("/profile/evidence", params={"skill": "fastapi"}).json()
    assert [e["claim_id"] for e in ev] == ["C-WIDGET-TRACKER-001"]
    assert ev[0]["source_ref"].endswith(":L24") and ev[0]["source_quote"]
    again = client.post("/profile/claims/C-WIDGET-TRACKER-001/confirm", json={})
    assert again.status_code == 409
    claims = client.get("/profile/claims").json()
    assert {c["id"]: c["resume_lines"] for c in claims}["C-WIDGET-TRACKER-001"] == [24]
    variants_out = client.get("/profile/variants").json()
    assert variants_out[0]["id"] == "main" and len(variants_out[0]["coverage"]) == 7


def test_caveat_rules_links_and_audit(pcfg):
    run_batch(pcfg, "widget-tracker", PROJECT_CLAIMS)
    res, cav = "C-WIDGET-TRACKER-001", "C-WIDGET-TRACKER-002"
    with session_scope(pcfg) as s:
        with pytest.raises(claims_mod.LedgerError, match="only a CONFIRMED"):
            claims_mod.add_caveat(s, cav, [res])
        claims_mod.confirm(s, cav)
    with session_scope(pcfg) as s:
        with pytest.raises(claims_mod.LedgerError, match="itself"):
            claims_mod.add_caveat(s, cav, [cav])
        with pytest.raises(claims_mod.LedgerError, match="unknown claim"):
            claims_mod.add_caveat(s, cav, ["C-NOPE-001"])
    with session_scope(pcfg) as s:
        assert claims_mod.add_caveat(s, cav, [res]) == [res]
        assert claims_mod.add_caveat(s, cav, [res]) == []  # idempotent
    with session_scope(pcfg) as s:
        claims_mod.confirm(s, res)
    with session_scope(pcfg) as s:
        with pytest.raises(claims_mod.LedgerError, match="can't also be one"):
            claims_mod.add_caveat(s, res, [cav])  # no chains / no reverse link
        assert claims_mod.caveat_links(s) == ({cav: [res]}, {res: [cav]})
        log = s.scalars(select(AuditLog).where(AuditLog.action == "claim_caveat_add")).all()
        assert [(a.actor, a.entity_id) for a in log] == [("owner", cav)]
        assert json.loads(log[0].details_json) == {"targets": [res]}
        ev = claims_mod.evidence(s, pcfg, "fastapi")
        assert [(e["claim_id"], e["is_caveat"], e["caveats"]) for e in ev] == [(res, False, [cav])]
    with session_scope(pcfg) as s:
        assert claims_mod.remove_caveat(s, cav, [res]) == [res]
        assert claims_mod.caveat_links(s) == ({}, {})


def test_caveat_api_shows_links_and_guards_owner_action(pcfg):
    run_batch(pcfg, "widget-tracker", PROJECT_CLAIMS)
    with session_scope(pcfg) as s:
        claims_mod.confirm(s, "C-WIDGET-TRACKER-002")
    client = TestClient(create_app(pcfg), base_url="http://127.0.0.1:8000")
    url = "/profile/claims/C-WIDGET-TRACKER-002/caveat"
    body = {"targets": ["C-WIDGET-TRACKER-001"]}
    assert client.post(url, data=body).status_code == 415
    evil = client.post(url, json=body, headers={"Origin": "http://attacker.example"})
    assert evil.status_code == 403
    ok = client.post(url, json=body)
    assert ok.status_code == 200 and ok.json()["caveat_for"] == ["C-WIDGET-TRACKER-001"]
    claims = {c["id"]: c for c in client.get("/profile/claims").json()}
    assert claims["C-WIDGET-TRACKER-001"]["caveats"] == ["C-WIDGET-TRACKER-002"]
    assert claims["C-WIDGET-TRACKER-001"]["caveat_for"] == []
    bad = client.post("/profile/claims/C-WIDGET-TRACKER-001/caveat", json={"targets": []})
    assert bad.status_code == 409  # PROPOSED claim can't be a caveat
    gone = client.post(url + "/remove", json=body)
    assert gone.status_code == 200 and gone.json()["caveat_for"] == []

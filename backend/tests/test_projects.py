"""projects.yaml validation, comment-preserving append, change/removal -> STALE (SYNTHETIC)."""

import pytest
from sqlalchemy import func, select

from ia.core.db import session_scope
from ia.core.models import AuditLog, Claim, EvidenceSource, Project, ResumeVariant, VariantBullet
from ia.profile import claims as claims_mod
from ia.profile import projects as projects_mod
from tests.profile_env import PROJECTS_YAML, make_profile_cfg


@pytest.fixture
def pcfg(cfg, tmp_path):
    return make_profile_cfg(cfg, tmp_path)


def write(pcfg, text):
    (pcfg.config_dir / "projects.yaml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    "bad, message",
    [
        (PROJECTS_YAML.replace("status: in_progress", "status: done"), "status"),
        (
            PROJECTS_YAML + "  - {id: widget-tracker, name: X, status: ended, kind: project}\n",
            "duplicate project id",
        ),
        (PROJECTS_YAML.replace("repo: someone/widget-tracker", "repo: not a repo"), "owner/name"),
        (PROJECTS_YAML.replace("kind: project", "kind: hobby"), "kind"),
        (
            PROJECTS_YAML.replace(
                "    on_resume: true", "    on_resume: true\n    evidence: [x.pdf]"
            ),
            "evidence file 'x.pdf'",
        ),
        (PROJECTS_YAML.replace("id: widget-tracker", "id: Widget_Tracker"), "kebab-case"),
    ],
)
def test_validation_errors(pcfg, bad, message):
    write(pcfg, bad)
    with pytest.raises(projects_mod.ProjectsError, match=message):
        projects_mod.load(pcfg)


def test_append_keeps_comments_and_validates(pcfg):
    entry = projects_mod.ProjectEntry(
        id="new-one", name="New One", status="paused", kind="experience", aliases=["New One"]
    )
    projects_mod.append(pcfg, entry)
    text = (pcfg.config_dir / "projects.yaml").read_text(encoding="utf-8")
    assert text.startswith("# SYNTHETIC projects for tests (comment must survive `append`)")
    assert [p.id for p in projects_mod.load(pcfg)] == ["widget-tracker", "new-one"]
    with pytest.raises(projects_mod.ProjectsError, match="already exists"):
        projects_mod.append(pcfg, entry)


def _seed_claim(s, pcfg, status="CONFIRMED"):
    src = EvidenceSource(
        kind="resume", ref="resume:main.tex@x", path=str(pcfg.resumes_dir), content_hash="h"
    )
    s.add(src)
    s.flush()
    s.add(
        Claim(
            id="C-WIDGET-TRACKER-001",
            project_id="widget-tracker",
            kind="project",
            text="Building a FastAPI service (in progress).",
            status=status,
            qualifier="in_progress",
            source_id=src.id,
            source_ref="resume:main.tex@x:L24",
            source_quote="Built a FastAPI service",
        )
    )
    s.add(ResumeVariant(id="main", file="main.tex", role_families_json="[]"))
    s.flush()
    s.add(
        VariantBullet(
            variant_id="main",
            line=24,
            section="Projects",
            kind="bullet",
            project_id="widget-tracker",
            text="t",
            text_hash="hash-24",
        )
    )
    from ia.core.models import BulletClaim

    s.add(BulletClaim(text_hash="hash-24", claim_id="C-WIDGET-TRACKER-001"))


def test_change_marks_claims_stale_and_flags_variants_never_deletes(pcfg):
    with session_scope(pcfg) as s:
        assert projects_mod.sync_db(s, pcfg)["added"] == ["widget-tracker"]
        _seed_claim(s, pcfg)
    write(pcfg, PROJECTS_YAML.replace("status: in_progress", "status: paused"))
    with session_scope(pcfg) as s:
        report = projects_mod.sync_db(s, pcfg)
        assert report["changed"] == ["widget-tracker"]
        c = s.get(Claim, "C-WIDGET-TRACKER-001")
        assert c.status == "STALE" and "status" in c.stale_reason
        v = s.get(ResumeVariant, "main")
        assert v.flagged and "STALE" in v.flag_reason
        assert claims_mod.stale_claim_ids(s) == {"C-WIDGET-TRACKER-001"}
    write(pcfg, "projects: []\n")
    with session_scope(pcfg) as s:
        assert projects_mod.sync_db(s, pcfg)["removed"] == ["widget-tracker"]
        assert s.get(Project, "widget-tracker").removed_at is not None  # kept, not deleted
        assert s.scalar(select(func.count()).select_from(Claim)) == 1
        actions = set(s.scalars(select(AuditLog.action)))
        assert {"project_add", "project_change", "project_remove", "transition"} <= actions


def test_notes_only_change_is_not_staleness(pcfg):
    with session_scope(pcfg) as s:
        projects_mod.sync_db(s, pcfg)
        _seed_claim(s, pcfg)
    write(pcfg, PROJECTS_YAML.replace("    on_resume: true", "    on_resume: true\n    notes: hi"))
    with session_scope(pcfg) as s:
        assert projects_mod.sync_db(s, pcfg)["unchanged"] == ["widget-tracker"]
        assert s.get(Claim, "C-WIDGET-TRACKER-001").status == "CONFIRMED"

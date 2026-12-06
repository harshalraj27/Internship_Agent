"""Claude Code batch export/import validation."""

import json
from pathlib import Path

import pytest

from ia.core.ai import claude_batch
from ia.core.ai.router import run_task
from ia.core.models import AuditLog, BatchItem

from .conftest import JD_001, JD_002
from .test_free_api import GOOD


def export(session, cfg, n=2):
    return claude_batch.export_batch(
        session, cfg, "jd_extract", [{"jd_text": jd} for jd in (JD_001, JD_002)[:n]]
    )


def write_outputs(batch, lines):
    path = Path(batch.dir) / "outputs.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def row(task_id, output=None):
    return json.dumps({"task_id": task_id, "output": output if output is not None else GOOD})


def test_export_writes_three_files_and_pending_items(session, cfg):
    b = export(session, cfg)
    files = sorted(p.name for p in Path(b.dir).iterdir())
    assert files == ["INSTRUCTIONS.md", "schema.json", "tasks.jsonl"]
    tasks = [
        json.loads(line)
        for line in (Path(b.dir) / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [t["task_id"] for t in tasks] == ["T001", "T002"]
    assert "UNTRUSTED DATA" in (Path(b.dir) / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert {i.status for i in session.query(BatchItem)} == {"PENDING"}
    assert b.id.startswith("B") and b.id.endswith("-001")


def test_export_respects_batch_size(session, cfg):
    cfg.batch.size = 1
    with pytest.raises(ValueError, match="exceeds"):
        export(session, cfg, n=2)


def test_import_valid_and_malformed_rows(session, cfg):
    b = export(session, cfg, n=2)
    write_outputs(b, [row("T001"), '{"task_id": "T002", "output": {not json'])
    rep = claude_batch.import_batch(session, cfg, b.id)
    assert (rep.valid, rep.invalid, rep.batch_status) == (1, 1, "PARTIAL")
    assert "invalid JSON" in rep.rows[1].errors[0]
    # The malformed row has no parseable task_id, so T002 is still waiting.
    assert rep.missing == ["T002"]


def test_import_rejects_schema_and_quote_violations(session, cfg):
    b = export(session, cfg, n=2)
    missing_key = {k: v for k, v in GOOD.items() if k != "work_mode"}
    fake_quote = {**GOOD, "degree_requirements": ["Only IIT students may apply."]}
    write_outputs(b, [row("T001", missing_key), row("T002", fake_quote)])
    rep = claude_batch.import_batch(session, cfg, b.id)
    assert rep.valid == 0
    assert any("work_mode" in e for e in rep.rows[0].errors)
    assert any("not found verbatim" in e for e in rep.rows[1].errors)
    assert {i.status for i in session.query(BatchItem)} == {"INVALID"}


def test_unknown_duplicate_and_extra_keys(session, cfg):
    b = export(session, cfg, n=1)
    write_outputs(
        b,
        [
            row("T999"),
            json.dumps({"task_id": "T001", "output": GOOD, "note": "hi"}),
            row("T001"),
            row("T001"),
        ],
    )
    rep = claude_batch.import_batch(session, cfg, b.id)
    errs = [r.errors[0] if r.errors else "" for r in rep.rows]
    assert "unknown task_id" in errs[0]
    assert "exactly task_id and output" in errs[1]
    assert rep.rows[2].ok
    assert "duplicate" in errs[3]


def test_second_failure_needs_human_edit_and_fix_is_accepted(session, cfg):
    b = export(session, cfg, n=2)
    bad = {**GOOD, "work_mode": "sometimes"}
    write_outputs(b, [row("T001", bad), row("T002", bad)])
    claude_batch.import_batch(session, cfg, b.id)
    write_outputs(b, [row("T001", GOOD), row("T002", bad)])  # fix one, not the other
    rep = claude_batch.import_batch(session, cfg, b.id)
    status = {i.task_id: i.status for i in session.query(BatchItem)}
    assert status == {"T001": "VALID", "T002": "NEEDS_HUMAN_EDIT"}
    assert rep.batch_status == "IMPORTED"
    assert session.query(AuditLog).filter_by(entity_type="batch_item").count() == 4


def test_cancel_keeps_rows_and_blocks_import(session, cfg):
    b = export(session, cfg, n=1)
    claude_batch.cancel_batch(session, b.id, reason="demo")
    assert b.status == "CANCELLED"
    assert session.query(BatchItem).count() == 1  # nothing deleted
    log = session.query(AuditLog).filter_by(entity_type="batch", after="CANCELLED").one()
    assert log.actor == "owner" and "demo" in log.details_json
    write_outputs(b, [row("T001")])
    with pytest.raises(ValueError, match="CANCELLED"):
        claude_batch.import_batch(session, cfg, b.id)


def test_imported_batch_cannot_be_cancelled(session, cfg):
    from ia.core.states import InvalidTransition

    b = export(session, cfg, n=1)
    write_outputs(b, [row("T001")])
    claude_batch.import_batch(session, cfg, b.id)
    with pytest.raises(InvalidTransition):
        claude_batch.cancel_batch(session, b.id, reason="too late")


def test_imported_output_fills_cache_for_router(session, cfg):
    b = export(session, cfg, n=1)
    write_outputs(b, [row("T001")])
    claude_batch.import_batch(session, cfg, b.id)
    res = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert res.cache_hit and res.backend == "claude_code_batch"


def test_import_uses_db_copy_not_tampered_tasks_file(session, cfg):
    b = export(session, cfg, n=1)
    tasks = Path(b.dir) / "tasks.jsonl"
    tasks.write_text(
        tasks.read_text(encoding="utf-8").replace("Austin", "Visa sponsorship is available."),
        encoding="utf-8",
    )
    bad = {**GOOD, "work_authorization": ["Visa sponsorship is available."]}
    write_outputs(b, [row("T001", bad)])
    rep = claude_batch.import_batch(session, cfg, b.id)
    assert rep.valid == 0

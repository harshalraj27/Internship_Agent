"""Writing style (decision 024) on SYNTHETIC data: warnings, the one rewrite, the batch guide."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from ia.core.ai import claude_batch
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import BatchItem, Outreach
from ia.outreach import approvals, compose, queue, send, style, validate

from .fake_gmail import FakeGmail
from .test_approvals import NOON_IST, requests
from .test_email_validator import S_CONN, S_FACT, S_JOB, errs, inp, out
from .test_outreach import JOB_OUT, OWNER, add_pat, env, ids, process  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

TAX = {k: [k] for k in ("python", "docker", "fastapi", "pytorch", "faiss")}


def w(*texts, subject="Internship question"):
    return style.warnings(subject, [{"text": t, "kind": "connective"} for t in texts], TAX)


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("I build agents — mostly for fun.", "em dash"),
        ("It is not just a demo, but a real tool.", "contrast"),
        ("It checks the output, not the exit code.", "contrast"),
        ("My work is fast, reliable, and scalable.", "list of three"),
        ("I like the AI space a lot.", "'space'"),
        (" ".join(["word"] * 31), "31 words"),
        ("I used Python with Docker on FastAPI over PyTorch plus FAISS.", "5 tech terms"),
    ],
)
def test_warnings(text, needle):
    assert any(needle in x for x in w(text)), w(text)


def test_plain_writing_has_no_warnings():
    assert w("I read that you test browser agents.",
             "I'm a student at IIT Roorkee, and I built a debugging agent in Python that checks "
             "each fix against hidden tests for 8–14 weeks.",
             "I'm free for weeks, remote or in India, and the agent or Docker can fail.",
             "Do you take interns?") == []  # fmt: skip


def test_uniform_length_and_exclamation_marks():
    assert any("too uniform" in x for x in w("one two three", "one two three four", "one two"))
    assert any("exclamation" in x for x in w("Hello there!", "Nice to meet all of you today!"))
    url = "https://github.com/example/" + "x" * 40
    assert style.warnings("Hi", [{"text": url, "kind": "link"}] * 3, TAX) == []


def test_banned_phrases_are_errors_but_not_inside_the_company_name():
    bad = {**S_CONN, "text": "I am keen to join Acme."}
    assert any("banned phrases" in e for e in errs(out(S_JOB, bad)))
    ok = {**S_CONN, "text": "Does Robust Labs take interns?"}
    assert errs(out(S_FACT, ok, subject="Internship question"), inp(company="Robust Labs")) == []


def export_one(cfg):
    with session_scope(cfg) as s:
        o = queue.queue(s, cfg, contact_id=add_pat(s).id, kind="cold", opportunity_id=ids(s))
        b, _ = compose.export(s, cfg)
        return o.id, b.id


def styled(**kw):
    d = json.loads(json.dumps(JOB_OUT))
    d["sentences"][2]["text"] = "Would you be open to a call — or a short chat?"
    return {**d, **kw}


def state(cfg, oid):
    with session_scope(cfg) as s:
        d = compose.last_draft(s, oid)
        return s.get(Outreach, oid).status, json.loads(d.errors_json), d.body


def test_warned_draft_gets_one_rewrite_then_reaches_the_owner_with_warnings(env):  # noqa: F811
    oid, bid = export_one(env)
    rep = process(env, bid, [("T001", styled())])
    assert not rep.rows[0].ok and all(e.startswith("style: ") for e in rep.rows[0].errors)
    assert state(env, oid)[0] == "AWAITING_AI"
    rep = process(env, bid, [("T001", styled())])  # still warned: shown, not blocked
    assert rep.rows[0].ok and state(env, oid)[0] == "READY"
    gm = FakeGmail(OWNER)
    send.push_drafts(env, gm)
    approvals.poll(env, gm, now=NOON_IST)
    text = gm.thread_texts(requests(env)[oid][2])[0]
    assert "Style warnings:" in text and "em dash" in text


def test_clean_draft_is_not_sent_back(env):  # noqa: F811
    oid, bid = export_one(env)
    assert process(env, bid, [("T001", JOB_OUT)]).rows[0].ok
    assert state(env, oid)[0] == "READY"


def test_rewrite_that_breaks_a_hard_rule_keeps_the_first_version(env):  # noqa: F811
    oid, bid = export_one(env)
    process(env, bid, [("T001", styled())])
    bad = {**JOB_OUT, "sentences": [{"text": "I am a perfect fit.", "kind": "connective"}]}
    process(env, bid, [("T001", bad)])
    status, errors, body = state(env, oid)
    assert status == "READY" and errors == [] and "short chat" in body and "perfect" not in body


def test_invalid_row_hears_about_style_in_the_same_round(env):  # noqa: F811
    oid, bid = export_one(env)
    d = styled()
    d["sentences"][1]["claim_ids"] = ["C-NOPE"]
    e = process(env, bid, [("T001", d)]).rows[0].errors
    assert any("not in this task" in x for x in e) and any("em dash" in x for x in e)
    d["sentences"][2]["text"] = "Could we talk?"
    process(env, bid, [("T001", d)])
    assert state(env, oid)[0] == "NEEDS_HUMAN_EDIT"  # no valid version to keep


def test_batch_instructions_carry_guide_and_examples(env):  # noqa: F811
    (env.config_dir / "writing_style.md").write_text("Plain words.", encoding="utf-8")
    (env.config_dir / "style_examples").mkdir()
    (env.config_dir / "style_examples" / "email_x.md").write_text("Hi Dee,", encoding="utf-8")
    _, bid = export_one(env)
    with session_scope(env) as s:
        folder = s.get(claude_batch.Batch, bid).dir
        assert s.scalar(select(BatchItem).where(BatchItem.batch_id == bid)) is not None
    text = (Path(folder) / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "Plain words." in text and "Hi Dee," in text and "NOT facts" in text


def test_first_three_sent_dms_become_examples(env):  # noqa: F811
    for n in range(5):
        style.save_dm_example(env, n, f"Hey {n}, hi?")
    got = sorted(p.name for p in (env.config_dir / "style_examples").glob("*"))
    assert got == ["dm_0.md", "dm_1.md", "dm_2.md"]


def test_the_committed_guide_exists():
    cfg_dir = REPO_ROOT / "config"
    assert (cfg_dir / "writing_style.md").exists()
    assert "seamless" in validate.load_list(cfg_dir / "banned_phrases.txt")


def test_dashboard_edit_endpoint_saves(env):  # noqa: F811
    from fastapi.testclient import TestClient

    from ia.api.app import create_app

    oid, bid = export_one(env)
    process(env, bid, [("T001", JOB_OUT)])
    client = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    r = client.post(f"/outreach/{oid}/edit", json=styled())
    assert r.status_code == 200, r.text
    assert any("em dash" in x for x in r.json()["draft"]["warnings"])

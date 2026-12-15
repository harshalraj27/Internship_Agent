"""Dashboard step 10: diff of your edits against Claude's version, and "save as style example"
(writes config/style_examples/ only when asked). SYNTHETIC data; nothing is sent."""

from __future__ import annotations

import json
import shutil

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.outreach import compose, edits

from .test_outreach import JOB_OUT, drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def test_word_diff_reads_back_exactly():
    a, b = "I built it with FastAPI.\n\nThanks", "I built it with FastAPI for teams.\n\nThanks"
    ops = edits.words(a, b)
    assert "".join(o.text for o in ops if o.op != "insert") == a
    assert "".join(o.text for o in ops if o.op != "delete") == b
    assert [o.text for o in ops if o.op != "equal"] == ["FastAPI.", "FastAPI for teams."]


def test_diff_and_style_example(env):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    _gm, oid, _ = drafted(env)
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    assert c.get(f"/outreach/{oid}/diff").json() is None  # Claude's version, no edit yet
    assert c.post(f"/outreach/{oid}/style-example", json={}, headers=JSON).status_code == 409
    sents = json.loads(json.dumps(JOB_OUT["sentences"]))
    sents[1]["text"] = "I built Widget Tracker with FastAPI and Docker for small teams."
    with session_scope(env) as s:
        compose.owner_edit(s, env, oid, subject="Internship at Acme", sentences=sents)
    d = c.get(f"/outreach/{oid}/diff").json()
    assert d["before_version"] < d["after_version"] and d["after_origin"] == "owner_edit"
    ins = "".join(o["text"] for o in d["body"] if o["op"] == "insert")
    assert "small teams" in ins and d["changed"] > 0 and d["example_saved"] is False
    assert any(o["op"] == "delete" for o in d["subject"])
    path = edits.example_path(env, oid)
    assert not path.exists()  # viewing the diff writes nothing
    assert c.post(f"/outreach/{oid}/style-example", content="{}").status_code == 415
    r = c.post(f"/outreach/{oid}/style-example", json={}, headers=JSON).json()
    assert r["file"] == f"config/style_examples/email_{oid}.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("Subject: Internship at Acme\n\nHi Pat,") and "small teams" in text
    assert c.get(f"/outreach/{oid}/diff").json()["example_saved"] is True

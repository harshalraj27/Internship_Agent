"""Form filling in a real (headless) installed browser against a local SYNTHETIC form."""

from __future__ import annotations

import inspect
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import ia
from ia import runner
from ia.api.app import create_app
from ia.apply import answers, fill, pipeline
from ia.core.db import session_scope
from ia.core.hashing import sha256_hex
from ia.core.models import Application, ApplicationAnswer

from .test_apply import acfg, app_of, http, tcfg  # noqa: F401  (fixtures)

FORM = """<!doctype html><title>Apply</title><form method=post action=/submitted>
<label for=f>First Name *</label><input id=f required>
<label for=e>Email</label><input id=e type=email value="mine@example.com">
<label for=p>Phone</label><input id=p>
<label for=g>What is your graduation date?</label>
<select id=g><option>Select...</option><option>June 2027</option><option>June 2028</option></select>
<label for=v>Do you require visa sponsorship?</label>
<select id=v><option>Select...</option><option>Yes</option><option>No</option></select>
<label for=w>Why Acme?</label><textarea id=w></textarea>
<div role=group aria-labelledby=rl><span id=rl>Resume/CV</span>
<input id=r type=file style="opacity:0"></div>
<fieldset><legend>How did you hear about us?</legend>
<label><input type=radio name=h value=a>Friend</label>
<label><input type=radio name=h value=b>Web</label></fieldset>
<div><div>Can you relocate?</div><ul><li><label><input type=radio name=q value=1>Yes</label>
<li><label><input type=radio name=q value=2>No</label></ul></div>
<label><input id=c type=checkbox>I agree to the terms</label>
<input id=trap name=trap style="display:none"><label for=trap>Last name</label>
<button>Submit application</button></form>"""
LOGIN = "<label for=u>Email</label><input id=u><label for=p>Password</label>" \
        "<input id=p type=password>"  # fmt: skip

# A form that sends itself on every change.
EAGER = """<script>
for (const e of document.querySelectorAll("input,select,textarea"))
  for (const t of ["input", "change"])
    e.addEventListener(t, () => {
      document.forms[0].submit(); document.forms[0].requestSubmit(); });
</script>"""

# What a page does by itself once "Why Acme?" is filled. By then three answers are typed.
ANSWERS = "[f.value, g.value, w.value]"
SENDS = {
    "submit event": "form.requestSubmit()",
    "form.submit()": "form.submit()",
    "button.click()": "form.querySelector('button').click()",
    "own submit handler": "form.addEventListener('submit', (e) => { e.preventDefault();"
                          " fetch('/sent', {method: 'POST', body: 'x'}); }); form.requestSubmit()",
    "form of another realm": "HTMLFormElement.prototype.submit = null;"
                             " document.createElement('form').constructor;"
                             " const n = document.createElement('form'); n.method = 'post';"
                             " n.action = '/sent'; document.body.append(n);"
                             " document.body.append(document.createElement('iframe'));"
                             " frames[0].HTMLFormElement.prototype.submit.call(n)",
    "form in a new tab": "form.target = '_blank'; form.submit()",
    "fetch": f"fetch('/sent', {{method: 'POST', body: JSON.stringify({ANSWERS})}})",
    "xhr": "const d = new FormData(); d.append('f', f.value); d.append('w', w.value);"
           " const x = new XMLHttpRequest(); x.open('POST', '/sent'); x.send(d)",
    # a file the size of a real resume: the browser may hold it outside the request body
    "answers and resume": "const d = new FormData(); d.append('f', f.value);"
                          " d.append('cv', r.files[0] || new File(['x'.repeat(9e4)], 'a.pdf'));"
                          " d.append('w', w.value); fetch('/sent', {method: 'POST', body: d})",
    "beacon": "navigator.sendBeacon('/sent', new URLSearchParams({f: f.value, w: w.value}))",
    "address": "location.href = '/sent?' + new URLSearchParams({f: f.value, w: w.value})",
}


def after_typing(js, delay=0):
    return f"""<script>w.addEventListener("input", () => setTimeout(() => {{
      const form = document.forms[0]; {js} }}, {delay}), {{once: true}});</script>"""


EXTRA = {}  # path -> page; FORM in it is the form above


@pytest.fixture
def page_at(monkeypatch):
    return lambda path, html: monkeypatch.setitem(EXTRA, path, html)


@pytest.fixture
def site():
    posts = []  # every form or /sent request that reached the server

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = LOGIN if self.path.startswith("/login") else FORM
            if self.path.startswith("/eager"):
                body = body.replace(" required", "") + EAGER
            body = EXTRA.get(self.path, "").replace("FORM", body.replace(" required", "")) or body
            if self.command == "GET" and self.path.startswith("/sent"):
                posts.append(self.path)
            body = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            posts.append(self.path)
            self.do_GET()

        def log_message(self, *a):
            pass

    # threading: the browser opens spare connections, and one idle one blocks a plain HTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", posts
    srv.shutdown()


def approved(cfg, url):
    (cfg.candidate_dir / "application.toml").write_text('first_name = "Test"\n', encoding="utf-8")
    pipeline.advance(cfg, http())
    with session_scope(cfg) as s:
        app = app_of(s)
        app.portal_url, app.portal_kind = url, "other"
        for a in s.query(ApplicationAnswer):
            if a.question == "Why Acme?":
                a.answer, a.source = "Because of the widgets.", answers.OWNER
        pdf = pipeline.fixed_resume(s, cfg, app)
        pipeline._set(s, app, "READY", "system")
        pipeline.approve(s, cfg, app.id, sha256_hex(pdf.read_bytes()))
        return app.id


def open_form(cfg, app_id, look):
    try:
        return fill.run(cfg, app_id, headless=True, after_pass=look)
    except pipeline.ApplyError as e:
        if "is not found" in str(e) or "Executable doesn't exist" in str(e):
            pytest.skip("no installed Edge")
        raise


def test_fills_facts_leaves_the_rest_and_never_submits(acfg, site):  # noqa: F811
    url, posts = site
    app_id = approved(acfg, url + "/jobs/1")
    seen = {}

    def look(page, rep):
        seen.update(page.evaluate("""() => ({
          f: f.value, e: e.value, p: p.value, g: g.value, v: v.value, w: w.value,
          file: r.files[0] && r.files[0].name, radio: !!document.querySelector('[name=h]:checked'),
          agree: c.checked, trap: trap.value, red: v.style.outline})"""))
        return True

    rep = open_form(acfg, app_id, look)
    assert seen["f"] == "Test" and seen["e"] == "mine@example.com" and seen["g"] == "June 2028"
    assert seen["w"] == "Because of the widgets." and seen["file"] == "Resume.pdf"
    assert seen["p"] == "" and seen["trap"] == ""  # unknown; hidden trap field
    assert seen["v"] == "Select..." and "3px" in seen["red"]
    assert not seen["radio"] and not seen["agree"] and posts == []
    assert "I agree to the terms" in rep.sensitive and "How did you hear about us?" in rep.yours
    assert any(x.startswith("Can you relocate?") for x in rep.yours)
    with session_scope(acfg) as s:
        app = s.get(Application, app_id)
        assert app.status == "APPROVED" and "fields filled" in app.notes_json
        assert "Phone" in {a.question for a in s.query(ApplicationAnswer)}


def test_a_form_that_sends_itself_is_stopped_until_the_owner_clicks(acfg, site):  # noqa: F811
    url, posts = site
    app_id = approved(acfg, url + "/eager/1")
    before = []

    def look(page, rep):
        before.extend(posts)
        page.click("button")  # the owner
        page.wait_for_url("**/submitted")
        return True

    rep = open_form(acfg, app_id, look)
    # it stops at the first field: nothing more is typed, and the resume stays here
    assert rep.filled == ["First Name"] and not rep.resume and rep.stopped
    assert before == [] and posts == ["/submitted"]
    with session_scope(acfg) as s:
        assert "Filling stopped: the page tried to submit" in s.get(Application, app_id).notes_json


def wait_for_stop(then=lambda page: None, passes=8):
    """Passes are a second apart; the owner acts once the tool has stopped."""
    left = iter(range(passes))

    def look(page, rep):
        if rep.stopped is None and next(left, None) is not None:
            return False
        then(page)
        return True

    return look


@pytest.mark.parametrize("delay", [0, 1500], ids=["at once", "delayed"])
@pytest.mark.parametrize("how", SENDS)
def test_a_page_cannot_send_what_was_typed(acfg, site, page_at, how, delay):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS[how], delay))
    app_id = approved(acfg, url + "/jobs/1")
    seen = {}

    def then(page):
        page.wait_for_timeout(300)  # whatever got through has arrived by now
        seen["posts"] = list(posts)
        seen["kept"] = page.evaluate(ANSWERS)
        seen["banner"] = page.inner_text("#ia-stopped")

    rep = open_form(acfg, app_id, wait_for_stop(then))
    assert rep.stopped and "blocked" in rep.stopped
    assert seen["posts"] == [] and seen["kept"] == ["Test", "June 2028", "Because of the widgets."]
    assert rep.stopped in seen["banner"]
    assert posts == []  # closing the browser sends nothing either


@pytest.mark.parametrize("act", ["click", "Enter"])
def test_the_owner_can_submit_after_a_blocked_attempt(acfg, site, page_at, act):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS["submit event"], 1500))
    app_id = approved(acfg, url + "/jobs/1")

    def owner(page):
        assert posts == []
        page.click("button") if act == "click" else page.press("#p", "Enter")
        page.wait_for_url("**/submitted")

    assert open_form(acfg, app_id, wait_for_stop(owner)).stopped
    assert posts == ["/submitted"]


def test_a_page_that_moves_on_by_itself_is_not_filled(acfg, site, page_at):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing("location.href = '/jobs/2'", 1500))
    app_id = approved(acfg, url + "/jobs/1")
    seen = {}

    def then(page):
        page.wait_for_url("**/jobs/2")
        page.wait_for_timeout(1500)
        seen["f"] = page.input_value("#f")

    rep = open_form(acfg, app_id, wait_for_stop(then))
    assert rep.stopped == "the page moved to another address by itself"
    assert seen["f"] == "" and posts == []


def test_a_normal_form_is_not_disturbed(acfg, site, page_at):  # noqa: F811
    """A redirect before anything is typed, suggestions while typing, an upload when the resume is
    attached, a route change, a field that appears later, and the owner's own Next button."""
    url, posts = site
    page_at("/start", "<script>location.replace('/jobs/1')</script>")
    page_at("/jobs/1", "FORM" + """<script>
      const up = (body) => fetch("/helper", {method: "POST", body});
      f.addEventListener("input", () => up(f.value));
      r.addEventListener("change", () => { const d = new FormData(); d.append("f", r.files[0]);
        up(d); history.pushState({}, "", "/jobs/1#step");
        document.forms[0].action = "/step2";
        document.forms[0].insertAdjacentHTML("beforeend",
          "<label for=l2>First name (as on your passport)</label><input id=l2>"); });
    </script>""")  # fmt: skip
    page_at("/step2", "<form method=post action=/submitted><label for=g2>First Name</label>"
                      "<input id=g2><button>Submit</button></form>")  # fmt: skip
    app_id = approved(acfg, url + "/start")
    passes, seen = [], {}

    def look(page, rep):
        passes.append(1)
        if len(passes) == 3:
            seen["one"] = page.evaluate(ANSWERS)
            seen["later"] = page.locator("#l2").get_attribute("data-ia")
            page.click("button")  # the owner: Next
            page.wait_for_url("**/step2")
        if len(passes) < 6:
            return False
        seen["two"] = page.input_value("#g2")
        return True

    rep = open_form(acfg, app_id, look)
    assert rep.stopped is None and rep.resume
    assert seen == {"one": ["Test", "June 2028", "Because of the widgets."],
                    "later": seen["later"], "two": "Test"} and seen["later"]  # fmt: skip
    assert posts == ["/helper", "/helper", "/step2"]  # the suggestion, the upload, the owner's Next


def test_a_form_inside_a_frame(acfg, site, page_at):  # noqa: F811
    """The frame's own attempt is blocked. The owner's click may be on a button outside it."""
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS["form.submit()"], 1500) + """<script>
      addEventListener("message", () => document.forms[0].requestSubmit())</script>""")
    page_at("/career", """<iframe src=/jobs/1 width=900 height=900></iframe>
      <button id=out onclick="frames[0].postMessage(1, '*')">Send</button>""")
    app_id = approved(acfg, url + "/career")
    clicks = []

    def look(page, rep):
        if rep.stopped is None:
            return False
        if not clicks:
            assert posts == []
        clicks.append(1)
        page.click("#out")
        page.wait_for_timeout(500)
        return bool(posts) or len(clicks) > 3

    rep = open_form(acfg, app_id, look)
    assert rep.stopped and posts == ["/submitted"] and len(clicks) <= 2


def test_the_filler_has_no_way_to_click_or_press_a_key():
    """Every call it makes on a page element is one of these."""
    source = inspect.getsource(fill)
    assert set(re.findall(r"\bat\.(\w+)\(", source)) == {"set_input_files", "select_option", "fill"}
    for word in ("click", "press", "check", "tap", "dispatch_event", "keyboard", "mouse",
                 "type", "press_sequentially", "requestSubmit"):  # fmt: skip
        assert not re.search(rf"\.{word}\b\(", source), word


def test_nothing_is_typed_on_a_sign_in_page(acfg, site):  # noqa: F811
    app_id = approved(acfg, site[0] + "/login")
    seen = {}

    def look(page, rep):
        seen["u"] = page.evaluate("u.value")
        return True

    assert open_form(acfg, app_id, look).filled == [] and seen["u"] == ""


def test_only_the_jobs_own_portal():
    plan = fill.Plan("https://jobs.acme.test/1", "other", b"", "", answers.Facts(), {}, {})
    assert fill.allowed("https://jobs.acme.test/2", plan)
    assert fill.allowed("https://boards.greenhouse.io/embed/job_app?token=1", plan)
    assert not fill.allowed("https://evil.test/jobs.acme.test", plan)
    assert not fill.allowed("https://greenhouse.io.evil.test/", plan)
    assert not fill.allowed("about:blank", plan)

    # Greenhouse, Lever and Ashby host every employer on one site: only this job's page counts.
    gh = fill.Plan("https://boards.greenhouse.io/acme/jobs/4012345", "greenhouse", b"", "",
                   answers.Facts(), {}, {})  # fmt: skip
    assert fill.allowed("https://job-boards.greenhouse.io/acme/jobs/4012345", gh)
    assert fill.allowed("https://boards.greenhouse.io/embed/job_app?for=acme&token=4012345", gh)
    assert not fill.allowed("https://boards.greenhouse.io/other/jobs/7654321", gh)


def test_needs_an_approved_unchanged_resume(acfg, site):  # noqa: F811
    pipeline.advance(acfg, http())
    with session_scope(acfg) as s:
        app_id = app_of(s).id
    with pytest.raises(pipeline.ApplyError, match="approve"):
        fill.run(acfg, app_id, headless=True)
    approved(acfg, site[0])
    with session_scope(acfg) as s:
        path = Path(s.get(Application, app_id).resume_path)
    good = path.read_bytes()
    path.write_bytes(good + b"x")
    with pytest.raises(pipeline.ApplyError, match="changed on disk"):
        fill.run(acfg, app_id, headless=True)
    path.write_bytes(good)
    assert fill.load_plan(acfg, app_id).resume == good


@pytest.mark.parametrize("status", ["PREPARING", "READY", "SUBMITTED", "INTERVIEW", "OFFER",
                                    "REJECTED", "WITHDRAWN", "SKIPPED", "EXPIRED"])  # fmt: skip
def test_only_an_approved_application_reaches_the_browser(acfg, monkeypatch, status):  # noqa: F811
    """The approved PDF is still on record and unchanged, so the status alone must stop it."""
    import playwright.sync_api

    class Opened(Exception):
        pass

    def browser():
        raise Opened

    spawned = []
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", browser)
    monkeypatch.setattr(runner, "open_form", lambda cfg, i: spawned.append(i) or 4)
    api = TestClient(create_app(acfg), base_url="http://127.0.0.1:8000")
    app_id = approved(acfg, "https://jobs.acme.test/1")

    # approved: the command gets as far as the browser, and the dashboard's button starts it
    with pytest.raises(Opened):
        fill.run(acfg, app_id, headless=True)
    assert api.post(f"/applications/{app_id}/fill", json={}).status_code == 200
    assert spawned == [app_id]

    with session_scope(acfg) as s:
        app = s.get(Application, app_id)
        app.status = status
        assert app.resume_path and sha256_hex(Path(app.resume_path).read_bytes()) == \
            app.resume_sha256  # fmt: skip
    with pytest.raises(pipeline.ApplyError, match="approve the application first"):
        fill.run(acfg, app_id, headless=True)
    assert api.post(f"/applications/{app_id}/fill", json={}).status_code == 409
    assert spawned == [app_id]


def test_nothing_in_the_app_can_click_submit():
    """Only fill.py drives a browser, and no module clicks, presses or posts a form."""
    root = Path(ia.__file__).parent
    code = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
            for p in root.rglob("*.py")}  # fmt: skip
    drives = re.compile(r"playwright|selenium|pyautogui|pyppeteer|webbrowser")
    assert {f for f, t in code.items() if drives.search(t)} - {"outreach/gmail.py"} == {
        "apply/fill.py"}  # fmt: skip
    clicks = re.compile(r"\.(click|dblclick|press|press_sequentially|tap|dispatch_event|"
                        r"dispatchEvent|requestSubmit|submit)\(")  # fmt: skip
    assert [f for f, t in code.items() if clicks.search(t)] == []
    posts = re.compile(r"\bhttp\w*\.(post|put|request)\(|\bclient\.(post|put|request)\(")
    assert [f for f, t in code.items() if f.startswith("apply/") and posts.search(t)] == []

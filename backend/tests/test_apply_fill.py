"""Form filling in a real (headless) installed browser against a local SYNTHETIC form."""

from __future__ import annotations

import inspect
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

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


def test_a_form_that_sends_itself_is_stopped_until_the_owner_allows_it(acfg, site):  # noqa: F811
    url, posts = site
    app_id = approved(acfg, url + "/eager/1")
    before = []

    def submit(page):
        before.extend(posts)
        page.click("button")
        page.wait_for_url("**/submitted")

    rep = open_form(acfg, app_id, steps(lambda page: page.click("button"), allow, submit))
    # it stops at the first field: nothing more is typed, and the resume stays here
    assert rep.filled == ["First Name"] and not rep.resume and rep.stopped
    assert before == [] and posts == ["/submitted"]
    with session_scope(acfg) as s:
        notes = s.get(Application, app_id).notes_json
        assert "Filling stopped: a form submission was blocked" in notes


def control(page):
    """The tool's own tab."""
    [tab] = [p for p in page.context.pages if p.title().startswith("Internship Agent")]
    return tab


def steps(*acts):
    """One act per pass; each gets the website's page. The first runs after everything is filled."""
    left = iter(acts)

    def look(page, rep):
        act = next(left, None)
        if act is None:
            return True
        act(page)
        return False

    return look


def allow(page):  # the owner, in the tool's tab; it counts from the next pass
    control(page).click("text=Allow this website to send")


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
        seen["bar"] = page.inner_text("#ia-bar")

    rep = open_form(acfg, app_id, wait_for_stop(then))
    assert rep.stopped and "blocked" in rep.stopped
    assert seen["posts"] == [] and seen["kept"] == ["Test", "June 2028", "Because of the widgets."]
    assert rep.stopped in seen["bar"] and posts == []


@pytest.mark.parametrize("act", ["click", "Enter"])
def test_the_owner_can_submit_after_a_blocked_attempt(acfg, site, page_at, act):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS["submit event"], 1500))
    app_id = approved(acfg, url + "/jobs/1")

    def submit(page):
        assert posts == []
        page.click("button") if act == "click" else page.press("#p", "Enter")
        page.wait_for_timeout(300)

    def later(page):
        page.wait_for_timeout(1500)

    rep = open_form(acfg, app_id, steps(later, submit, allow, submit))
    assert rep.stopped and posts == ["/submitted"]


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
    assert rep.stopped == "the page moved to another address"
    assert seen["f"] == "" and posts == []


def test_a_normal_form_is_not_disturbed(acfg, site, page_at):  # noqa: F811
    """A redirect before anything is typed, suggestions while typing, an upload when the resume is
    attached, a route change, a field that appears later, and the owner's own Next button. Filling
    goes on only after the owner protects the page again."""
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
    seen = {}

    def first(page):
        page.wait_for_timeout(200)

    def check(page):
        seen["one"] = page.evaluate(ANSWERS)
        seen["later"] = page.locator("#l2").get_attribute("data-ia")
        allow(page)

    def go_on(page):
        page.click("button")  # the owner: Next
        page.wait_for_url("**/step2")

    def still_allowed(page):
        seen["allowed"] = page.input_value("#g2"), page.inner_text("#ia-bar")
        control(page).click("text=Protect again and continue filling")

    def last(page):
        seen["two"] = page.input_value("#g2")
        page.click("button")  # protected again: this must not get out
        page.wait_for_timeout(300)

    rep = open_form(acfg, app_id, steps(first, check, go_on, still_allowed, last))
    assert "blocked" in rep.stopped and rep.resume
    assert seen["one"] == ["Test", "June 2028", "Because of the widgets."] and seen["later"]
    assert seen["allowed"][0] == "" and "Sending is allowed" in seen["allowed"][1]
    assert seen["two"] == "Test"
    assert posts == ["/helper", "/helper", "/step2"]  # the suggestion, the upload, the owner's Next


def test_a_form_inside_a_frame(acfg, site, page_at):  # noqa: F811
    """The frame's own attempt is blocked. The button that allows it counts for every frame."""
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS["form.submit()"], 1500) + """<script>
      addEventListener("message", () => document.forms[0].requestSubmit())</script>""")
    page_at("/career", """<iframe src=/jobs/1 width=900 height=900></iframe>
      <button id=out onclick="frames[0].postMessage(1, '*')">Send</button>""")
    app_id = approved(acfg, url + "/career")

    def send(page):
        page.click("#out")
        page.wait_for_timeout(500)

    def blocked(page):
        page.wait_for_timeout(1500)
        send(page)
        assert posts == []

    rep = open_form(acfg, app_id, steps(blocked, allow, send))
    assert rep.stopped and posts == ["/submitted"]


# What the owner does while checking the form. None of it lets the website send.
GESTURES = {
    "click on a filled field": lambda p: p.click("#w"),
    "click on an empty field": lambda p: p.click("#p"),
    "click on a label": lambda p: p.click("label[for=p]"),
    "click on a blank area": lambda p: p.mouse.click(5, 5),
    "right-click": lambda p: p.click("#w", button="right"),
    "radio button": lambda p: p.click("[name=h][value=b]"),
    "checkbox": lambda p: p.click("#c"),
    "link": lambda p: p.click("#here"),
    "other button": lambda p: p.click("#other"),
    "Enter in a long answer": lambda p: p.press("#w", "Enter"),
    "Enter in a field": lambda p: p.press("#p", "Enter"),
    "Space on a radio button": lambda p: p.press("[name=h][value=b]", "Space"),
    "arrow key on a radio button": lambda p: p.press("[name=h][value=a]", "ArrowDown"),
    "typing": lambda p: p.type("#p", "123"),
    "third-party frame": lambda p: p.frame_locator("#ad").locator("body").click(),
}
# Answers in every way the guard knows, at once and later, again and again.
ON_GESTURE = """<style>body { margin: 40px }</style><a id=here href="#x">Help</a>
<button id=other type=button>More</button>
<iframe id=ad src="http://localhost:PORT/ad"></iframe><script>
  const form = document.forms[0], all = () => JSON.stringify([f.value, g.value, w.value]);
  const send = () => { try { form.requestSubmit(); } catch {} form.submit();
    fetch("/sent", {method: "POST", body: all()}).catch(() => {}); };
  const soon = () => { window.gestures = (window.gestures || 0) + 1;
    send(); for (const t of [50, 700, 1500]) setTimeout(send, t); };
  for (const t of ["pointerdown", "keydown", "click"]) addEventListener(t, soon, true);
  addEventListener("blur", soon);  // the focus went into the frame
</script>"""


@pytest.mark.parametrize("gesture", GESTURES)
def test_no_click_or_key_on_the_page_lets_it_send(acfg, site, page_at, gesture):  # noqa: F811
    url, posts = site
    page_at("/ad", "<body style='height:90px'>third party</body>")
    page_at("/jobs/1", "FORM" + ON_GESTURE.replace("PORT", url.rsplit(":", 1)[1]))
    app_id = approved(acfg, url + "/jobs/1")
    seen = {}

    def act(page):
        seen["filled"] = page.evaluate(ANSWERS)
        GESTURES[gesture](page)
        page.wait_for_timeout(1800)
        GESTURES[gesture](page)  # again, after a blocked attempt
        page.wait_for_timeout(1800)
        seen["gestures"] = page.evaluate("window.gestures")
        seen["tab"] = control(page).title()

    rep = open_form(acfg, app_id, steps(act))
    assert seen["filled"] == ["Test", "June 2028", "Because of the widgets."]
    assert seen["gestures"] and "blocked" in rep.stopped and posts == []
    assert seen["tab"] == "Internship Agent: Protected"


def test_a_click_while_the_tool_types_changes_nothing(acfg, site, page_at, monkeypatch):  # noqa: F811
    """The owner's click, and even the button in the control tab, between two fields: what is typed
    in this pass is protected, and the button counts after it."""
    url, posts = site
    page_at("/jobs/1", "FORM" + after_typing(SENDS["fetch"]) + after_typing(SENDS["beacon"]))
    app_id = approved(acfg, url + "/jobs/1")
    real, tell, states = fill.Guard.arm, fill.Guard._tell, []

    def arm(self, frame, field_id, answer=""):
        real(self, frame, field_id, answer)
        frame.page.mouse.click(5, 5)
        if len(self.answers) == 2:
            fill.Control.show(self.control, self)
            allow(frame.page)
        states.append(self.armed)

    def first_tell(self):  # a click between arming the network and arming the page
        if self.armed and not states:
            self.ctx.pages[-1].mouse.click(5, 5)
        tell(self)

    init = fill.Control.__init__
    monkeypatch.setattr(fill.Control, "__init__", lambda self, ctx, page: (
        init(self, ctx, page), setattr(fill.Guard, "control", self))[0])  # fmt: skip
    monkeypatch.setattr(fill.Guard, "control", None, raising=False)
    monkeypatch.setattr(fill.Guard, "arm", arm)
    monkeypatch.setattr(fill.Guard, "_tell", first_tell)
    seen = []

    def look(page, rep):
        seen.append((list(posts), page.evaluate("w.value")))
        return True

    rep = open_form(acfg, app_id, look)
    assert states and all(states)
    assert seen == [([], "Because of the widgets.")] and "blocked" in rep.stopped


def test_an_answer_the_owner_corrected_is_recognised(acfg, site, page_at):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM<script>const send = () => fetch('/sent', {method: 'POST',"
                       " body: JSON.stringify([f.value, w.value])}).catch(() => {});</script>")
    app_id = approved(acfg, url + "/jobs/1")

    def correct(page):
        page.fill("#f", "Corrected")
        page.fill("#w", "Something else")

    rep = open_form(acfg, app_id, steps(correct, lambda page: page.evaluate("send()")))
    assert posts == [] and rep.stopped == "a request with your answers was blocked"


LEAVING = {
    "beacon": "navigator.sendBeacon('/sent', all())",
    "keepalive": "fetch('/sent', {method: 'POST', body: all(), keepalive: true}).catch(() => {})",
    "keepalive request": "fetch(new Request('/sent', {method: 'POST', body: all(),"
                         " keepalive: true})).catch(() => {})",
    "xhr": "const x = new XMLHttpRequest(); x.open('POST', '/sent'); x.send(all())",
    "submit": "document.forms[0].submit()",
}  # fmt: skip


@pytest.mark.parametrize("how", LEAVING)
def test_closing_the_tab_does_not_send_the_answers(acfg, site, page_at, how):  # noqa: F811
    url, posts = site
    page_at("/jobs/1", "FORM<script>const all = () => JSON.stringify([f.value, g.value, w.value]);"
                       "for (const t of ['beforeunload', 'pagehide', 'unload', 'visibilitychange'])"
                       f" addEventListener(t, () => {{ {LEAVING[how]} }}, true);</script>")
    app_id = approved(acfg, url + "/jobs/1")

    def close(page):
        assert page.evaluate(ANSWERS)[0] == "Test"
        ctx = page.context
        page.close()
        ctx.pages[0].wait_for_timeout(700)

    open_form(acfg, app_id, steps(close))
    assert posts == []


@pytest.mark.parametrize("how", ["string", "form data", "beacon", "xhr"])
def test_a_request_in_the_instant_the_tab_closes(acfg, site, page_at, how):  # noqa: F811
    """No event announces it: a timer that keeps sending. The network layer alone loses some."""
    url, posts = site
    js = {"string": "fetch('/sent', {method: 'POST', body: all()}).catch(() => {})",
          "form data": "const d = new FormData(); d.append('f', f.value); d.append('w', w.value);"
                       " fetch('/sent', {method: 'POST', body: d}).catch(() => {})",
          "beacon": "navigator.sendBeacon('/sent', all())", "xhr": LEAVING["xhr"]}[how]  # fmt: skip
    page_at("/jobs/1", "FORM<script>const all = () => JSON.stringify([f.value, g.value, w.value]);"
                       f"const send = () => {{ {js} }};</script>")
    app_id = approved(acfg, url + "/jobs/1")

    def close(page):
        ctx = page.context
        page.evaluate("setInterval(send, 1); 0")
        page.click("#w")
        page.wait_for_timeout(500)
        page.close()
        ctx.pages[0].wait_for_timeout(700)

    open_form(acfg, app_id, steps(close))
    assert posts == []


def test_answers_are_not_handed_to_another_frame():
    """A frame of the page may belong to a third party: it gets the switch, not the answers."""
    class Frame:
        def evaluate(self, js, args):
            self.told = args

    form, other = Frame(), Frame()
    guard = fill.Guard(fill.FillReport())
    guard.ctx = SimpleNamespace(pages=[SimpleNamespace(frames=[form, other])])
    guard.arm(form, "1", "Because of the widgets.")
    assert form.told == [guard.key, True, [["Because of the widgets."] * 2]]
    assert other.told == [guard.key, True, []]


def test_the_page_cannot_release_the_guard(acfg, site, page_at):  # noqa: F811
    """It sees the function's name but not the key, and it cannot replace either."""
    url, posts = site
    page_at("/jobs/1", """<script>window.stolen = [];
      try { window.__iaArm = (k) => stolen.push(k); } catch {}
      try { Object.defineProperty(window, "__iaArm", {value: (k) => stolen.push(k)}); } catch {}
      delete window.__iaArm; window.__iaBlocked = () => { throw 1; };
      </script>FORM""" + after_typing("""
        for (const k of [undefined, "", "KEY", true, ...stolen]) window.__iaArm(k, false);
        if (window.__iaOwner) window.__iaOwner();
        const b = window.open("", "ia"); if (b) b.close();
        document.querySelector("#ia-bar")?.click();
        window.tried = String(window.__iaArm); """ + SENDS["own submit handler"]
        + "; form.submit(); " + SENDS["fetch"] + ".catch(() => {})", 1200))  # fmt: skip
    app_id = approved(acfg, url + "/jobs/1")
    seen = {}

    def then(page):
        page.wait_for_timeout(500)
        seen.update(page.evaluate("({tried: window.tried, stolen: window.stolen})"))
        seen["tab"] = control(page).title()

    rep = open_form(acfg, app_id, wait_for_stop(then))
    assert seen["tried"] and seen["stolen"] == [] and seen["tab"] == "Internship Agent: Protected"
    assert not re.search(r"[0-9a-f]{32}", seen["tried"])
    assert "blocked" in rep.stopped and posts == []


def test_only_a_real_click_in_the_control_tab_allows_sending(acfg, site):  # noqa: F811
    """Not a scripted click, not a reloaded or reused tab, and never the tool by itself."""
    url, posts = site
    app_id = approved(acfg, url + "/jobs/1")
    titles = []

    def note(page):
        titles.append(control(page).title())

    def scripted(page):
        control(page).evaluate("""() => { const b = document.querySelector("button"); b.click();
          b.dispatchEvent(new MouseEvent("click", {bubbles: true})); }""")

    def reloaded(page):
        control(page).reload()

    def reused(page):  # an address typed into the control tab: that page is no control
        control(page).goto(url + "/other")

    def closed(page):
        note(page)
        control(page).close()

    def text(page):
        note(page)
        assert "can send anything on its page" in control(page).inner_text("p")

    def by_key(page):
        text(page)
        control(page).press("button", "Enter")  # the button works without a mouse

    def protect(page):
        note(page)
        control(page).click("text=Protect again")

    rep = open_form(acfg, app_id, steps(
        scripted, reloaded, closed, by_key, protect, note, reused, note))  # fmt: skip
    on, off = "Internship Agent: Protected", "Internship Agent: Sending is allowed"
    assert titles == [on, on, off, on, on] and posts == []
    assert rep.stopped == "the page moved to another address"  # the last step, to be safe


def test_what_the_guard_does_not_recognise(acfg, site, page_at):  # noqa: F811
    """The limits in decision 032, written down as they are. If one of these is blocked one day,
    change the decision too. The resume upload is allowed on purpose: that is how portals work."""
    url, posts = site
    sent = lambda i, body: f"fetch('/sent{i}', {{method: 'POST', body: {body}}});"  # noqa: E731
    page_at("/jobs/1", "FORM" + after_typing(
        sent(1, "f.value") + sent(2, "g.value") + sent(3, "w.value")  # split over requests
        + sent("-base64", "btoa(JSON.stringify([f.value, g.value, w.value]))")
        + sent("-short", "JSON.stringify([f.value.slice(0, 3), g.value.slice(0, 3)])"))
        + """<script>r.addEventListener("change", () => { const d = new FormData();
          d.append("cv", r.files[0]); fetch("/sent-resume", {method: "POST", body: d}); });
        </script>""")  # fmt: skip
    app_id = approved(acfg, url + "/jobs/1")
    rep = open_form(acfg, app_id, steps(lambda page: page.wait_for_timeout(500)))
    assert rep.stopped is None
    assert sorted(posts) == ["/sent-base64", "/sent-resume", "/sent-short",
                             "/sent1", "/sent2", "/sent3"]  # fmt: skip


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

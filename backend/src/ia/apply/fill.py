"""Fill an approved application's form in a visible browser, then leave it to the owner.

It types the facts and checked answers into empty text boxes and plain drop-downs, attaches the
approved resume, and colours every field: green = filled, orange = needs you, red = sensitive.
Many portals upload a file as soon as it is attached, so approving the resume and starting this
command is the owner's consent to that upload; nothing is attached before both.
It never clicks anything: no Submit, no Next, no consent box, no radio button. It types nothing on
a page with a password box, and never on a site other than the job's portal. Sign-in, CAPTCHAs and
the Submit button are the owner's. The browser is the installed Edge or Chrome with its own
profile in data/browser, so a portal sign-in lasts until the next application.

The page is read again every second, so forms with several steps are filled as they appear.

A page can also send itself, so from the first thing typed (`Guard`) a form submit, a form post and
a request that carries two or more of the answers are blocked. No click or key on the page changes
that. Only the button on the tool's own tab (`Control`), which the website cannot reach, lets the
website send; the tool types nothing while that is allowed. After a blocked attempt, or when the
page moves to another address, it types nothing more in this run. This is not a guarantee against
every page: see the limits in decision 032.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from sqlalchemy import select

from ia.apply import answers, pipeline
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Application, ApplicationAnswer, Opportunity
from ia.opportunities import scout, sources

SHARED = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")
JOB_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d{6,}", re.I)
SKIPPED_TYPES = ("hidden", "submit", "button", "image", "reset", "password", "search")

# Finds the controls not seen before and describes them. A control's question is its label, its
# group's label, or the nearest text above it.
SCAN = r"""
(skipped) => {
  const text = (e) => (e ? (e.innerText || e.textContent || "") : "").replace(/\s+/g, " ").trim();
  const byIds = (ids) => (ids || "").split(/\s+/).map((i) => text(document.getElementById(i)))
    .filter(Boolean).join(" ");
  const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none"
      && Number(s.opacity) > 0.05 && r.right > 0; };
  const question = (e) => {
    const group = e.closest("fieldset,[role=group],[role=radiogroup]");
    const own = byIds(e.getAttribute("aria-labelledby")) || [...(e.labels || [])].map(text)
      .filter(Boolean).join(" ") || e.getAttribute("aria-label") || "";
    if (["radio", "checkbox", "file"].includes(e.type)) {
      const g = group && (text(group.querySelector("legend"))
        || byIds(group.getAttribute("aria-labelledby")) || group.getAttribute("aria-label"));
      if (g) return g;
      if (e.type === "file") return [own, e.id, e.name].join(" ").trim();
      const all = e.name ? [...document.getElementsByName(e.name)] : [e];
      if (all.length > 1) {  // "Yes" is an option: the question is the text around the options
        const options = all.map((x) => [...(x.labels || [])].map(text).join(" ")).join(" ").length;
        for (let p = e.parentElement, i = 0; p && i < 8; i++, p = p.parentElement)
          if (all.every((x) => p.contains(x)) && text(p).length > options + 3) return text(p);
      }
    }
    if (own) return own;
    let p = e.parentElement;
    for (let i = 0; p && i < 4; i++, p = p.parentElement) {
      const t = text(p); if (t.length > 2 && t.length < 400) return t;
    }
    return e.placeholder || e.name || "";
  };
  if ([...document.querySelectorAll("input[type=password]")].some(shown)) return { login: true };
  window.__ia = window.__ia || 0;
  const out = [], names = new Set();
  for (const e of document.querySelectorAll("input,textarea,select")) {
    if (e.dataset.ia || e.disabled || e.readOnly || skipped.includes(e.type)) continue;
    if (e.type !== "file" && !shown(e)) continue;
    e.dataset.ia = String(++window.__ia);
    if (["radio", "checkbox"].includes(e.type) && e.name) {
      if (names.has(e.name)) continue;
      names.add(e.name);
    }
    out.push({ id: e.dataset.ia, tag: e.tagName.toLowerCase(), type: e.type || "",
      combo: e.getAttribute("role") === "combobox", label: question(e).slice(0, 600),
      required: e.required || e.getAttribute("aria-required") === "true",
      value: ["file", "radio", "checkbox"].includes(e.type) ? "" : e.value || "",
      options: e.tagName === "SELECT" ? [...e.options].map((o) => o.text.trim())
        .filter((t) => t && !/^(select|choose|please|-)/i.test(t)) : [] });
  }
  return { login: false, controls: out };
}"""
MARK = r"""([id, colour, note]) => {
  const e = document.querySelector(`[data-ia="${id}"]`);
  const box = e && (e.type === "file" || e.type === "radio" || e.type === "checkbox")
    ? e.closest("fieldset,[role=group],[role=radiogroup],div") || e : e;
  if (box) { box.style.outline = `3px solid ${colour}`; box.title = note; }
}"""
# Runs in every frame before the page's own scripts. `armed` changes only with the key, which the
# page never sees. The network layer loses requests that start while the tab closes, so scripted
# ones are also checked here for the answers, and all of them are refused from `pagehide` on.
GUARD = r"""(() => {
  const key = "KEY", tell = window.__iaBlocked, get = window.fetch;
  const send = HTMLFormElement.prototype.submit;
  const beacon = Navigator.prototype.sendBeacon, xhr = XMLHttpRequest.prototype.send;
  let armed = false, leaving = false, answers = [];
  Object.defineProperty(window, "__iaArm", { value: (k, on, typed) => {
    if (k === key) { armed = on; answers = typed; } } });
  const stop = (request) => {
    if (!armed) return false;
    tell(!!request);
    return true;
  };
  const carries = (url, body) => {  // as Guard._sends; other kinds of body are left to it
    let s = String(url instanceof Request ? url.url : url);
    if (typeof body === "string" || body instanceof URLSearchParams) s += "\n" + body;
    if (body instanceof FormData)
      for (const v of body.values()) if (typeof v === "string") s += "\n" + v;
    try { s += "\n" + decodeURIComponent(s.replaceAll("+", " ")); } catch { /* not encoded */ }
    const found = answers.map((both) => both.find((a) => a.trim().length >= 4
      && (s.includes(a.trim()) || s.includes(JSON.stringify(a.trim()).slice(1, -1)))));
    return new Set(found.filter(Boolean)).size >= 2;
  };
  const refuse = (url, body) => armed && (leaving || (carries(url, body) && stop(true)));
  window.addEventListener("submit", (e) => {
    if (stop()) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  HTMLFormElement.prototype.submit = function () { if (!stop()) send.call(this); };
  window.addEventListener("pagehide", () => { leaving = true; }, true);
  window.addEventListener("pageshow", () => { leaving = false; }, true);
  window.fetch = (...a) => refuse(a[0], a[1]?.body)
    ? Promise.reject(new TypeError("Failed to fetch")) : get.apply(window, a);
  Navigator.prototype.sendBeacon = function (...a) {
    return refuse(...a) ? false : beacon.apply(this, a); };
  XMLHttpRequest.prototype.send = function (...a) {
    if (refuse("", a[0])) this.abort(); else xhr.apply(this, a); };
})()"""
ARM = "(a) => window.__iaArm && window.__iaArm(...a)"
VALUES = """(ids) => ids.map((id) => {
  const e = document.querySelector(`[data-ia="${id}"]`); return e ? e.value : ""; })"""
# Information only: the page could remove it, and clicks go through it.
BAR = r"""([text, colour]) => {
  let b = document.getElementById("ia-bar");
  if (!text) return b && b.remove();
  if (!b) {
    b = document.createElement("div"); b.id = "ia-bar"; b.setAttribute("role", "status");
    document.documentElement.append(b);
  }
  if (b.textContent === text) return;
  b.textContent = text;
  b.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:12px;"
    + `background:${colour};color:#fff;font:16px sans-serif;pointer-events:none`;
}"""
# The tool's own tab. Returned as a handle to this one document, so nothing else can answer for it.
CONTROL = r"""() => {
  document.body.style.cssText =
    "font:18px/1.5 sans-serif;max-width:640px;margin:48px auto;padding:0 16px";
  const h = document.createElement("h1"), p = document.createElement("p");
  const b = document.createElement("button");
  p.setAttribute("role", "status");
  b.style.cssText = "font:inherit;padding:12px 20px";
  document.body.append(h, p, b);
  let shown = "", wanted = null, next = null;
  b.addEventListener("click", (e) => {
    if (e.isTrusted) { wanted = next; b.disabled = true; } });
  return {
    take: () => { const w = wanted; wanted = null; return w; },
    show: ([title, text, button, then]) => {
      if (shown === title + text) { b.disabled = !button; return; }
      shown = title + text; next = then;
      document.title = `Internship Agent: ${title}`;
      h.textContent = title; p.textContent = text;
      b.textContent = button; b.hidden = b.disabled = !button;
    } };
}"""
TAB = 'the "Internship Agent" tab'
GREEN, ORANGE, RED = "#16a34a", "#f59e0b", "#dc2626"
BLUE, BROWN = "#1d4ed8", "#b45309"  # of the bar: white text is readable on them


@dataclass
class FillReport:
    filled: list[str] = field(default_factory=list)
    yours: list[str] = field(default_factory=list)
    sensitive: list[str] = field(default_factory=list)
    questions: list[answers.Question] = field(default_factory=list)
    resume: bool = False
    stopped: str | None = None  # why the tool stopped typing before the owner closed the form


@dataclass
class Plan:
    """Everything needed while the browser is open; no database session stays open."""

    url: str
    portal_kind: str
    resume: bytes  # exactly the approved PDF
    resume_name: str
    facts: answers.Facts
    known: dict[str, tuple[str, str | None]]  # question -> (kind, answer) on this application
    remembered: dict[str, str]


class Guard:
    """Blocks what the page sends, from the first thing the tool types until the owner allows it
    in the control tab. It cannot tell a click of the owner's from the page's own doing, so no
    event on the page changes it. Changed only between passes, so never while the tool types."""

    def __init__(self, rep: FillReport) -> None:
        self.rep, self.armed, self.allowed = rep, False, False
        self.key = secrets.token_hex(16)
        # (frame, field) -> what the tool typed and what is there now, to recognise it in a request
        self.answers: dict[tuple[Any, str], tuple[str, str]] = {}
        self.frames: list[Any] = []  # where it was typed

    def install(self, ctx: Any) -> None:
        self.ctx = ctx
        ctx.expose_binding("__iaBlocked", lambda source, request=False: self.stop(
            "a request with your answers was blocked" if request is True else
            "a form submission was blocked"))  # fmt: skip
        ctx.add_init_script(GUARD.replace("KEY", self.key))
        ctx.route("**/*", self.request)

    def stop(self, why: str) -> None:
        self.rep.stopped = self.rep.stopped or why

    def arm(self, frame: Any, field_id: str, answer: str = "") -> None:
        """Before each thing typed or attached: the network first, then every frame."""
        if frame not in self.frames:
            self.frames.append(frame)
        if answer:
            self.answers[frame, field_id] = (answer, answer)
        self.armed = True
        self._tell()

    def allow(self, on: bool) -> None:
        """The owner's choice in the control tab."""
        self.allowed, self.armed = on, not on

    def settle(self) -> None:
        """Each pass: frames that loaded since the last one, and answers the owner corrected."""
        from playwright.sync_api import Error

        for frame in self.frames:
            ids = [i for f, i in self.answers if f is frame]
            with suppress(Error):  # the frame is gone or loading: what was typed still counts
                for i, now in zip(ids, frame.evaluate(VALUES, ids), strict=True):
                    self.answers[frame, i] = (self.answers[frame, i][0], now)
        self._tell()

    def _tell(self) -> None:
        from playwright.sync_api import Error

        for page in self.ctx.pages:
            for f in page.frames:
                # only what was typed in this frame: another one may belong to a third party
                typed = [list(both) for (at, _), both in self.answers.items() if at is f]
                with suppress(Error):  # a frame that is loading; `request` still covers it
                    f.evaluate(ARM, [self.key, self.armed, typed])

    def request(self, route: Any) -> None:
        from playwright.sync_api import Error

        block = self.armed and self._sends(route.request)
        with suppress(Error):  # the page was closed meanwhile
            if block:
                route.abort("aborted")  # keeps the page and what is typed in it
            else:
                route.continue_()

    def _sends(self, r: Any) -> bool:
        """Whether this request must not leave. Also notes a page that only moves."""
        if r.is_navigation_request() and r.method != "GET":
            self.stop("a form post was blocked")
            return True
        body = (r.post_data_buffer or b"").decode("utf-8", "replace")
        sent = f"{r.url}\n{body}"
        sent = f"{sent}\n{unquote_plus(sent)}".replace("\r\n", "\n")

        def carried(a: str) -> bool:  # "Yes" is in too many requests to mean anything
            return len(a) >= 4 and any(x in sent for x in (
                a, json.dumps(a)[1:-1], json.dumps(a, ensure_ascii=False)[1:-1]))  # fmt: skip

        found = {next((a for a in both if carried(a.strip())), "")
                 for both in self.answers.values()}  # fmt: skip
        if len(found - {""}) >= 2:
            self.stop("a request with your answers was blocked")
            return True
        if r.is_navigation_request() and self._ours(r):
            self.stop("the page moved to another address")
        return False

    def _ours(self, r: Any) -> bool:
        from playwright.sync_api import Error

        try:
            return r.frame in self.frames or r.frame.parent_frame is None
        except Error:  # a new tab
            return True


class Control:
    """The tool's own tab, with the only button that lets the website send. The website has no way
    to reach another tab's page, and the tool only reads whether the owner pressed the button."""

    def __init__(self, ctx: Any, page: Any) -> None:
        self.ctx = ctx
        self._draw(page)

    def _draw(self, page: Any) -> None:
        self.page, self.panel = page, page.evaluate_handle(CONTROL)

    def pressed(self) -> str | None:
        from playwright.sync_api import Error

        try:
            return self.panel.evaluate("(p) => p.take()")
        except Error:  # closed, reloaded, or used for another address: that is not a yes
            with suppress(Error):
                self.page.close()
            with suppress(Error):  # the whole browser is closing
                self._draw(self.ctx.new_page())
            return None

    def show(self, guard: Guard) -> None:
        stopped = guard.rep.stopped
        if guard.allowed:
            state = ("Sending is allowed", "The website can send anything on its page now, at any "
                     "moment. The tool types nothing meanwhile.", "Protect again" if stopped else
                     "Protect again and continue filling", "protect")  # fmt: skip
        elif guard.armed:
            state = ("Protected", "The tool blocks the usual ways the website could send the form, "
                     "also when you click Submit or Next. It does not hold back the resume: some "
                     "websites upload it as soon as it is attached. When you have checked every "
                     "answer, allow sending here, then click the website's own button. From then "
                     "on the website can send anything on its page, even before you click.",
                     "Allow this website to send", "allow")  # fmt: skip
        else:
            state = ("Not started", "The tool has typed nothing yet, and the website works as "
                     "usual.", "", "")  # fmt: skip
        self.panel.evaluate("(p, state) => p.show(state)", list(state))


def _bar(guard: Guard) -> list[str]:
    if guard.allowed:
        return ["Sending is allowed: this website can send anything on this page.", BROWN]
    if why := guard.rep.stopped:
        return [f"Internship Agent stopped filling: {why}. Check whether anything was sent, then "
                f"finish the form yourself. To send it, first allow it in {TAB}.", RED]  # fmt: skip
    if guard.armed:
        return [f"Protected: check your answers. To send, first allow it in {TAB}.", BLUE]
    return ["", ""]


def _key(label: str) -> str:
    return re.sub(r"\s*([*✱]|\(?(required|optional)\)?)\s*$", "", " ".join(label.split()),
                  flags=re.I).strip(" *✱:").lower()  # fmt: skip


def form_url(url: str, kind: str) -> str:
    base = url.split("?", 1)[0].rstrip("/")
    if kind == "lever" and not base.endswith("/apply"):
        return base + "/apply"
    if kind == "ashby" and not base.endswith("/application"):
        return base + "/application"
    return url


def allowed(frame_url: str, plan: Plan) -> bool:
    """Only the job's own portal, or an application system it embeds or hands over to."""
    host, home = urlsplit(frame_url).netloc.lower(), urlsplit(plan.url).netloc.lower()
    if not host or scout.blocked(frame_url):
        return False
    kind = sources.portal_kind(frame_url)
    if kind in SHARED:  # one site for many employers: the address must name this job
        ids = JOB_ID.findall(plan.url)
        return not ids or ids[-1].lower() in frame_url.lower()
    if host == home:
        return True
    if kind not in ("other", "linkedin"):
        return True
    return plan.portal_kind == "other" and host.endswith("." + home.removeprefix("www."))


def load_plan(cfg: Config, app_id: int) -> Plan:
    from ia.outreach import personal

    with session_scope(cfg) as s:
        app = s.get(Application, app_id)
        if app is None:
            raise pipeline.ApplyError(f"no application {app_id}")
        pdf = pipeline.approved_resume(app)
        if not app.portal_url:
            raise pipeline.ApplyError("this job has no application link")
        if host := scout.blocked(app.portal_url):
            raise pipeline.ApplyError(f"{host} is never automated: open the job there yourself")
        rows = s.scalars(select(ApplicationAnswer).where(
            ApplicationAnswer.application_id == app_id)).all()  # fmt: skip
        opp = s.get(Opportunity, app.opportunity_id)
        return Plan(url=form_url(app.portal_url, app.portal_kind), portal_kind=app.portal_kind,
                    resume=pdf, resume_name=personal.load(cfg).attachment_name,
                    facts=answers.facts(cfg, app.variant_id or "", opp.location if opp else ""),
                    known={_key(a.question): (a.kind, a.answer) for a in rows},
                    remembered=answers.remembered(s))  # fmt: skip


def _question(c: dict[str, Any]) -> answers.Question:
    kind = "long" if c["tag"] == "textarea" else "file" if c["type"] == "file" else \
        "select" if c["options"] or c["combo"] else "text"  # fmt: skip
    label = c["label"].strip()
    text = re.sub(r"\s*[*✱]", "", label).strip()  # marks of a required field
    return answers.Question(text, bool(c["required"]) or text != label,
                            c["options"], kind)  # fmt: skip


def fill_page(page: Any, plan: Plan, guard: Guard) -> None:
    """One pass over every frame of the page: fill what is new and known, colour the rest."""
    for frame in page.frames:
        if not allowed(frame.url, plan):
            continue
        found = frame.evaluate(SCAN, list(SKIPPED_TYPES))
        if found["login"]:
            continue
        for c in found["controls"]:
            if guard.rep.stopped:
                return
            if c["label"]:
                _control(frame, c, plan, guard)


def _control(frame: Any, c: dict[str, Any], plan: Plan, guard: Guard) -> None:
    rep, q = guard.rep, _question(c)
    at = frame.locator(f'[data-ia="{c["id"]}"]')

    def mark(colour: str, note: str) -> None:
        frame.evaluate(MARK, [c["id"], colour, note])

    if c["type"] == "file":
        if re.search(r"resume|r[ée]sum[ée]|\bcv\b", q.text, re.I) and not re.search(
                r"cover|transcript", q.text, re.I) and not rep.resume:  # fmt: skip
            guard.arm(frame, c["id"])
            at.set_input_files({"name": plan.resume_name, "mimeType": "application/pdf",
                                "buffer": plan.resume})  # fmt: skip
            rep.resume = True
            return mark(GREEN, "Internship Agent: the resume you approved")
        rep.yours.append(q.text)
        return mark(ORANGE, "Internship Agent: attach this file yourself")
    kind, answer, _ = answers.decide(q, plan.facts, plan.remembered)
    stored = plan.known.get(_key(q.text))
    if kind != "sensitive" and stored and stored[0] != "sensitive" and stored[1]:
        kind, answer = stored
    if stored is None:
        rep.questions.append(q)
    if kind == "sensitive":
        rep.sensitive.append(q.text)
        return mark(RED, "Internship Agent: only you can answer this")
    if c["value"].strip() and not c["options"]:
        return None  # the owner or the site filled it already
    typed = c["type"] not in ("radio", "checkbox") and not c["combo"]
    if answer and typed:
        if c["options"]:
            if answer in c["options"]:
                guard.arm(frame, c["id"], answer)
                at.select_option(label=answer)
                rep.filled.append(q.text)
                return mark(GREEN, "Internship Agent: check this")
        else:
            guard.arm(frame, c["id"], answer)
            at.fill(answer)
            rep.filled.append(q.text)
            return mark(GREEN, "Internship Agent: check this")
    rep.yours.append(q.text)
    # shortcut: custom drop-downs and radio buttons get a suggestion, not a click; add per-portal
    # handling if choosing them by hand turns out to be most of the work.
    return mark(ORANGE, f"Internship Agent suggests: {answer}" if answer else
                "Internship Agent: please answer this")  # fmt: skip


def run(cfg: Config, app_id: int, *, headless: bool = False,
        after_pass: Callable[[Any, FillReport], bool] | None = None) -> FillReport:  # fmt: skip
    """Open the form and keep filling until the owner closes its tabs. `after_pass` (tests)
    returns True to stop."""
    from playwright.sync_api import Error, sync_playwright

    plan, rep = load_plan(cfg, app_id), FillReport()
    guard = Guard(rep)
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                cfg.data_dir / "browser", channel=cfg.apply.browser_channel, headless=headless,
                no_viewport=True, service_workers="block")  # fmt: skip  (they hide requests)
            guard.install(ctx)
            control = Control(ctx, ctx.pages[0] if ctx.pages else ctx.new_page())
            control.show(guard)
            ctx.new_page().goto(plan.url, wait_until="domcontentloaded")

            def tabs() -> list[Any]:
                return [p for p in ctx.pages if p is not control.page]

            while tabs():
                if pressed := control.pressed():
                    guard.allow(pressed == "allow")
                guard.settle()
                for tab in tabs():
                    try:
                        if not rep.stopped and not guard.allowed:
                            fill_page(tab, plan, guard)
                        tab.evaluate(BAR, _bar(guard))
                    except Error:
                        pass  # the page is loading or was closed; the next pass reads it again
                with suppress(Error):  # closed just now: `pressed` opens it again
                    control.show(guard)
                if after_pass and tabs() and after_pass(tabs()[0], rep):
                    break
                try:
                    if tabs():
                        tabs()[0].wait_for_timeout(1000)
                except Error:
                    pass
            ctx.close()
    except Error as e:
        if not rep.filled:
            text = str(e).splitlines()[0][:200]
            _save(cfg, app_id, rep, f"the browser could not open the form: {text}")
            raise pipeline.ApplyError(text) from None
    _save(cfg, app_id, rep, None)
    return rep


def _save(cfg: Config, app_id: int, rep: FillReport, problem: str | None) -> None:
    """Questions seen on the form are stored, so the owner's answers are there next time."""
    with session_scope(cfg) as s:
        app = s.get(Application, app_id)
        assert app is not None
        opp = s.get(Opportunity, app.opportunity_id)
        answers.store(s, app, rep.questions, answers.facts(
            cfg, app.variant_id or "", opp.location if opp else ""))  # fmt: skip
        n = len(set(rep.yours) | set(rep.sensitive))
        pipeline.note(app, "form", problem or (
            f"form opened: {len(rep.filled)} fields filled, resume "
            f"{'attached' if rep.resume else 'not attached'}, {n} left for you"
            + (f". Filling stopped: {rep.stopped}" if rep.stopped else "")))  # fmt: skip


def summary(rep: FillReport) -> str:
    return json.dumps({"filled": rep.filled, "resume": rep.resume, "yours": rep.yours,
                       "sensitive": rep.sensitive, "stopped": rep.stopped},
                      indent=2, ensure_ascii=False)  # fmt: skip

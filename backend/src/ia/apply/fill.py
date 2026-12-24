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

A page can also send itself, so from the first thing typed until the owner's next real click or
Enter (`Guard`), a form submit, a form post and a request that carries two or more of the typed
answers are blocked. Then, and also when the page only moves to another address by itself, the tool
types nothing more and says so on the page. This is not a guarantee against every page: see the
limits in decision 032.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from sqlalchemy import select

from ia.apply import answers, pipeline
from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import Application, ApplicationAnswer
from ia.opportunities import sources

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
# Runs in every frame before the page's own scripts. The tool never clicks or presses a key, so a
# trusted click or Enter is the owner's. Other keys are the owner typing, not sending.
GUARD = r"""(() => {
  let armed = false;
  window.__iaArm = (on) => { armed = on; };
  const stop = () => { if (armed) window.__iaBlocked(); return armed; };
  for (const t of ["pointerdown", "keydown", "click"]) window.addEventListener(t, (e) => {
    if (!e.isTrusted || (t === "keydown" && e.key !== "Enter")) return;
    armed = false; window.__iaOwner(); }, true);
  window.addEventListener("submit", (e) => {
    if (stop()) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  const send = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { if (!stop()) send.call(this); };
})()"""
ARM = "(on) => window.__iaArm && window.__iaArm(on)"
BANNER = r"""(why) => {
  if (document.getElementById("ia-stopped")) return;
  const b = document.createElement("div");
  b.id = "ia-stopped"; b.setAttribute("role", "alert");
  b.textContent = `Internship Agent stopped filling: ${why}. Check whether anything was sent, `
    + "then finish the form yourself.";
  b.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:12px;"
    + "background:#dc2626;color:#fff;font:16px sans-serif;pointer-events:none";
  document.documentElement.append(b);
}"""
GREEN, ORANGE, RED = "#16a34a", "#f59e0b", "#dc2626"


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
    """Tells what the page does by itself from what the owner does. Armed by the tool's typing,
    disarmed by the owner's click or Enter; in between, nothing may be sent."""

    def __init__(self, rep: FillReport) -> None:
        self.rep, self.armed, self.release = rep, False, False
        self.answers: set[str] = set()  # what was typed, to recognise it in a request
        self.frames: list[Any] = []  # where it was typed

    def install(self, ctx: Any) -> None:
        ctx.expose_binding("__iaOwner", lambda source: self.owner())
        ctx.expose_binding("__iaBlocked", lambda source: self.stop(
            "the page tried to submit the form by itself, which was blocked"))  # fmt: skip
        ctx.add_init_script(GUARD)
        ctx.route("**/*", self.request)

    def owner(self) -> None:
        self.armed, self.release = False, True

    def stop(self, why: str) -> None:
        self.rep.stopped = self.rep.stopped or why

    def arm(self, frame: Any, answer: str = "") -> None:
        """Before each thing typed or attached."""
        if frame not in self.frames:
            self.frames.append(frame)
        if len(answer.strip()) >= 4:  # "Yes" is in too many requests to mean anything
            self.answers.add(answer.strip())
        if not self.armed:
            self.armed, self.release = True, False
            self._tell(frame.page, True)

    def settle(self, page: Any) -> None:
        """The owner clicked in one frame: the others may submit too."""
        if self.release:
            self._tell(page, False)

    @staticmethod
    def _tell(page: Any, on: bool) -> None:
        from playwright.sync_api import Error

        for f in page.frames:
            with suppress(Error):  # a frame that is loading; `request` still covers it
                f.evaluate(ARM, on)

    def request(self, route: Any) -> None:
        from playwright.sync_api import Error

        block = self.armed and self._sends(route.request)
        with suppress(Error):  # the page was closed meanwhile
            if block:
                route.abort("aborted")  # keeps the page and what is typed in it
            else:
                route.continue_()

    def _sends(self, r: Any) -> bool:
        """Whether this request must not leave. Also notes a page that only moves by itself."""
        if r.is_navigation_request() and r.method != "GET":
            self.stop("the page tried to post the form by itself, which was blocked")
            return True
        body = (r.post_data_buffer or b"").decode("utf-8", "replace")
        sent = f"{r.url}\n{body}"
        sent = f"{sent}\n{unquote_plus(sent)}".replace("\r\n", "\n")
        forms = ([a, json.dumps(a)[1:-1], json.dumps(a, ensure_ascii=False)[1:-1]]
                 for a in self.answers)  # fmt: skip
        if sum(any(x in sent for x in f) for f in forms) >= 2:
            self.stop("the page tried to send your answers by itself, which was blocked")
            return True
        if r.is_navigation_request() and self._ours(r):
            self.stop("the page moved to another address by itself")
        return False

    def _ours(self, r: Any) -> bool:
        from playwright.sync_api import Error

        try:
            return r.frame in self.frames or r.frame.parent_frame is None
        except Error:  # a new tab
            return True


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
    if not host:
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
        rows = s.scalars(select(ApplicationAnswer).where(
            ApplicationAnswer.application_id == app_id)).all()  # fmt: skip
        return Plan(url=form_url(app.portal_url, app.portal_kind), portal_kind=app.portal_kind,
                    resume=pdf, resume_name=personal.load(cfg).attachment_name,
                    facts=answers.facts(cfg, app.variant_id or ""),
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
            guard.arm(frame)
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
                guard.arm(frame, answer)
                at.select_option(label=answer)
                rep.filled.append(q.text)
                return mark(GREEN, "Internship Agent: check this")
        else:
            guard.arm(frame, answer)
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
    """Open the form and keep filling until the owner closes the browser. `after_pass` (tests)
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
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(plan.url, wait_until="domcontentloaded")
            while ctx.pages:
                for tab in list(ctx.pages):
                    try:
                        guard.settle(tab)
                        if not rep.stopped:
                            fill_page(tab, plan, guard)
                        if rep.stopped:
                            tab.evaluate(BANNER, rep.stopped)
                    except Error:
                        pass  # the page is loading or was closed; the next pass reads it again
                if after_pass and ctx.pages and after_pass(ctx.pages[0], rep):
                    ctx.close()
                    break
                try:
                    if ctx.pages:
                        ctx.pages[0].wait_for_timeout(1000)
                except Error:
                    pass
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
        answers.store(s, app, rep.questions, answers.facts(cfg, app.variant_id or ""))
        n = len(set(rep.yours) | set(rep.sensitive))
        pipeline.note(app, "form", problem or (
            f"form opened: {len(rep.filled)} fields filled, resume "
            f"{'attached' if rep.resume else 'not attached'}, {n} left for you"
            + (f". Filling stopped: {rep.stopped}" if rep.stopped else "")))  # fmt: skip


def summary(rep: FillReport) -> str:
    return json.dumps({"filled": rep.filled, "resume": rep.resume, "yours": rep.yours,
                       "sensitive": rep.sensitive, "stopped": rep.stopped},
                      indent=2, ensure_ascii=False)  # fmt: skip

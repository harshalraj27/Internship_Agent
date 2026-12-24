"""Fetching public pages and turning HTML into plain text. Nothing personal is ever sent:
requests carry only the URL and a generic User-Agent."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "internship-agent/0.2 (personal job search tool; public pages only)"
_BLOCK = {
    "p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section",
    "article", "header", "footer", "table", "blockquote", "pre",
}  # fmt: skip
_SKIP = {"script", "style", "noscript", "svg", "template", "head"}


class _Text(HTMLParser):
    def __init__(self, cell_sep: str = "", tag_sep: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title: str | None = None
        self._in_title = False
        self.cell_sep = cell_sep
        self.tag_sep = tag_sep  # fetched pages: " " at every tag, so <b>Jobs</b>hi@x reads apart
        self.links: list[str] = []  # href of every <a> (Phase 4: careers/contact/mailto)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if self.tag_sep:
            self.parts.append(self.tag_sep)
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href.strip())
        if tag in _SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in _BLOCK:
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(self.cell_sep)
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if self.tag_sep:
            self.parts.append(self.tag_sep)
        if tag in _SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title and self.title is None:
            self.title = data.strip() or None
        if not self.skip:
            self.parts.append(data)


def _parse(markup: str, cell_sep: str = "", tag_sep: str = "") -> tuple[str, str | None, list[str]]:
    """(plain text, <title>). Greenhouse sends HTML-escaped HTML, so unescape that first.

    `cell_sep` goes before each table cell. Board JDs keep "" so their text (and content
    hash, hence the extraction cache) doesn't change; fetched pages use " " so an infobox row
    reads "Number of employees 6,200" instead of "Number of employees6,200".
    """
    if "&lt;" in markup and "<p" not in markup:
        markup = html.unescape(markup)
    p = _Text(cell_sep, tag_sep)
    p.feed(markup)
    text = "".join(p.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip(), p.title, p.links


def html_to_text(markup: str, cell_sep: str = "") -> tuple[str, str | None]:
    text, title, _ = _parse(markup, cell_sep)
    return text, title


@dataclass
class Page:
    url: str
    final_url: str
    status: int | None
    text: str
    title: str | None
    error: str | None = None
    links: list[str] = field(default_factory=list)  # raw hrefs, in page order

    @property
    def ok(self) -> bool:
        return self.status == 200 and self.error is None


def fetch_page(url: str, client: httpx.Client) -> Page:
    try:
        r = client.get(url, follow_redirects=True)
    except httpx.HTTPError as e:
        return Page(url, url, None, "", None, error=type(e).__name__)
    ctype = r.headers.get("content-type", "")
    if r.status_code != 200 or "html" not in ctype:
        return Page(
            url, str(r.url), r.status_code, "", None, error=None if "html" in ctype else ctype
        )
    text, title, links = _parse(r.text, cell_sep=" ", tag_sep=" ")
    return Page(url, str(r.url), r.status_code, text, title, links=links)


class Robots:
    """robots.txt per host, read once per object. RFC 9309: 4xx means no rules, except 429;
    no answer, 429 or 5xx means do not crawl."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.hosts: dict[str, RobotFileParser | bool] = {}

    def allowed(self, url: str) -> bool:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.hosts:
            self.hosts[base] = self._read(base)
        rules = self.hosts[base]
        return rules if isinstance(rules, bool) else rules.can_fetch(USER_AGENT, url)

    def _read(self, base: str) -> RobotFileParser | bool:
        try:
            r = self.client.get(base + "/robots.txt", follow_redirects=True)
        except httpx.HTTPError:
            return False
        if r.status_code == 429 or r.status_code >= 500:
            return False
        if r.status_code != 200 or "html" in r.headers.get("content-type", ""):
            return True
        # shortcut: urllib ignores `*` inside a path; upgrade if a host relies on such rules.
        rp = RobotFileParser()
        rp.parse(r.text.splitlines())
        return rp


@dataclass
class JobPage:
    status: str  # ok | blocked (challenge or login) | gone | no_text | error
    url: str = ""  # after redirects
    title: str | None = None
    text: str = ""
    posted: Any = None
    deadline: Any = None


_LD = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
_POSTED = re.compile(r'itemprop="datePosted"[^>]*content="([^"]+)"', re.I)


def _job_ld(markup: str) -> dict[str, Any] | None:
    """The schema.org JobPosting a page publishes for search engines."""
    for block in _LD.findall(markup):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) \
            if isinstance(data, dict) else []  # fmt: skip
        for x in items:
            if isinstance(x, dict) and x.get("@type") == "JobPosting" and x.get("description"):
                return x
    return None


def fetch_job(url: str, client: httpx.Client) -> JobPage:
    """One public job page as text. Never works around a login or a bot check: that is
    `blocked`, and the owner opens the page."""
    try:
        r = client.get(url, follow_redirects=True)
    except httpx.HTTPError as e:
        return JobPage("error", url, text=type(e).__name__)
    final = str(r.url)
    if r.status_code in (404, 410):
        return JobPage("gone", final)
    if r.status_code in (401, 403, 429) or "cf_chl_opt" in r.text[:20000]:
        return JobPage("blocked", final)
    if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
        return JobPage("error", final, text=f"HTTP {r.status_code}")
    ld = _job_ld(r.text)
    if ld:
        text, _ = html_to_text(html.unescape(str(ld["description"])))
        return JobPage("ok" if len(text) >= 200 else "no_text", final, ld.get("title"), text,
                       ld.get("datePosted"), ld.get("validThrough"))  # fmt: skip
    text, title, _ = _parse(r.text, cell_sep=" ", tag_sep=" ")
    m = _POSTED.search(r.text)
    return JobPage("ok" if len(text) >= 400 else "no_text", final, title, text, m and m[1])


def client(timeout: float = 25) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"},
    )

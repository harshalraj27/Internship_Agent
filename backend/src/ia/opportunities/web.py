"""Fetching public pages and turning HTML into plain text. Nothing personal is ever sent:
requests carry only the URL and a generic User-Agent."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

import httpx

USER_AGENT = "internship-agent/0.2 (personal job search tool; public pages only)"
_BLOCK = {
    "p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section",
    "article", "header", "footer", "table", "blockquote", "pre",
}  # fmt: skip
_SKIP = {"script", "style", "noscript", "svg", "template", "head"}


class _Text(HTMLParser):
    def __init__(self, cell_sep: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title: str | None = None
        self._in_title = False
        self.cell_sep = cell_sep

    def handle_starttag(self, tag: str, attrs: list) -> None:  # noqa: ARG002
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


def html_to_text(markup: str, cell_sep: str = "") -> tuple[str, str | None]:
    """(plain text, <title>). Greenhouse sends HTML-escaped HTML, so unescape that first.

    `cell_sep` goes before each table cell. Board JDs keep "" so their text (and content
    hash, hence the extraction cache) doesn't change; fetched pages use " " so an infobox row
    reads "Number of employees 6,200" instead of "Number of employees6,200".
    """
    if "&lt;" in markup and "<p" not in markup:
        markup = html.unescape(markup)
    p = _Text(cell_sep)
    p.feed(markup)
    text = "".join(p.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip(), p.title


@dataclass
class Page:
    url: str
    final_url: str
    status: int | None
    text: str
    title: str | None
    error: str | None = None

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
    text, title = html_to_text(r.text, cell_sep=" ")
    return Page(url, str(r.url), r.status_code, text, title)


def client(timeout: float = 25) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"},
    )

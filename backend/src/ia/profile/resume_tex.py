"""Deterministic parser for the owner's LaTeX resume (Jake's-resume style macros).

It finds every claim-bearing line with its 1-based line number:
  headline         the "A | B | C" label under the name (a label, not a fact: no claim needed)
  subheading       \\resumeSubheading{...}{...}{...}{...}   (education, roles)
  project_heading  \\resumeProjectHeading{...}{...}         (project name + tech list)
  bullet           \\resumeItem{...}
  line             "\\textbf{Label:} ..." lines (Achievements, Technical Skills, Extracurriculars)

`clean()` turns LaTeX into plain text (for quoting, hashing and matching). The reorder-only
check compares a derived variant with its parent line by line: content lines must come from
the parent (wording is compared on cleaned text, so a moved `\\\\` or closing brace is fine but
any changed word is caught); markup-only lines must exist in the parent.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from ia.core.hashing import sha256_hex

COVERABLE = {"subheading", "project_heading", "bullet", "line"}


@dataclass
class Item:
    line: int
    section: str
    kind: str
    text: str
    raw: str
    project_id: str | None = None

    @property
    def text_hash(self) -> str:
        return sha256_hex(" ".join(self.text.split()))


_INLINE = re.compile(r"\\(?:textbf|emph|textit|underline|small|scshape|large|Huge)\s*\{([^{}]*)\}")
_HREF = re.compile(r"\\href\{[^{}]*\}\{([^{}]*)\}")
_COMMAND = re.compile(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?")


def clean(tex: str) -> str:
    s = tex.replace("\r", "")
    s = re.sub(r"(?<!\\)%.*$", "", s, flags=re.M)  # comments
    s = s.replace("\\\\", " ")
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\_", "_").replace("\\#", "#")
    s = s.replace("$|$", "|").replace("~", " ")
    s = re.sub(r"\\hfill", " | ", s)
    s = re.sub(r"\\vspace\{[^{}]*\}", " ", s)
    for _ in range(6):  # innermost-first; resumes nest at most a few levels
        new = _HREF.sub(r"\1", _INLINE.sub(r"\1", s))
        if new == s:
            break
        s = new
    s = _COMMAND.sub(" ", s)
    s = s.replace("{", " ").replace("}", " ").replace("$", "")
    s = s.replace("---", "\u2014").replace("--", "\u2013")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([,.;:)])", r"\1", s)
    s = re.sub(r"(\|\s*)+$", "", s).strip()
    s = re.sub(r"\(\s+", "(", s)
    return s


def _brace_groups(text: str, start: int, count: int) -> tuple[list[tuple[int, str]], int]:
    """Read `count` top-level {...} groups from text[start:]. Returns ([(offset, body)], end)."""
    groups: list[tuple[int, str]] = []
    i = start
    while len(groups) < count and i < len(text):
        if text[i] == "{":
            depth, j = 0, i
            while j < len(text):
                if text[j] == "{" and text[j - 1] != "\\":
                    depth += 1
                elif text[j] == "}" and text[j - 1] != "\\":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            groups.append((i, text[i + 1 : j]))
            i = j + 1
        elif text[i] in " \t\r\n":
            i += 1
        else:
            break
    return groups, i


def parse(tex: str, aliases: dict[str, list[str]] | None = None) -> list[Item]:
    """Parse a resume. `aliases` maps project_id -> names used for it (from projects.yaml);
    a subheading/project heading/section matching an alias assigns that project to the
    items under it."""
    text = tex.replace("\r\n", "\n")
    lines = text.split("\n")
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln) + 1)

    def line_of(pos: int) -> int:
        lo, hi = 0, len(offsets) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if offsets[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def match_project(*texts: str) -> str | None:
        for pid, names in (aliases or {}).items():
            for name in names:
                for t in texts:
                    if name and name.lower() in t.lower():
                        return pid
        return None

    items: list[Item] = []
    section = "Header"
    project: str | None = None
    in_doc = False
    for idx, raw_line in enumerate(lines):
        n = idx + 1
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("%"):
            continue
        if stripped.startswith("\\begin{document}"):
            in_doc = True
            continue
        if not in_doc:
            continue
        m = re.match(r"\\section\{([^}]*)\}", stripped)
        if m:
            section = clean(m.group(1))
            project = match_project(section)
            continue
        pos = offsets[idx] + raw_line.index(stripped[0])
        if stripped.startswith("\\resumeSubheading"):
            groups, _ = _brace_groups(text, pos + len("\\resumeSubheading"), 4)
            if groups:
                parts = [clean(g) for _, g in groups]
                first = line_of(groups[0][0])
                project = match_project(parts[0], section) or (
                    project if section != "Education" else None
                )
                items.append(
                    Item(
                        first,
                        section,
                        "subheading",
                        " | ".join(p for p in parts if p),
                        "".join(lines[first - 1 : line_of(groups[-1][0])]),
                        project,
                    )
                )
            continue
        if stripped.startswith("\\resumeProjectHeading"):
            groups, _ = _brace_groups(text, pos + len("\\resumeProjectHeading"), 2)
            if groups:
                body = clean(groups[0][1])
                first = line_of(groups[0][0])
                project = match_project(body)
                items.append(Item(first, section, "project_heading", body, groups[0][1], project))
            continue
        if stripped.startswith("\\resumeItem{"):
            groups, _ = _brace_groups(text, pos + len("\\resumeItem"), 1)
            if groups:
                items.append(Item(n, section, "bullet", clean(groups[0][1]), raw_line, project))
            continue
        if section == "Header":
            if "|" in stripped and "\\textbf" in stripped and "\\href" not in stripped:
                items.append(Item(n, section, "headline", clean(stripped), raw_line, None))
            continue
        if re.search(r"\\textbf\{[^{}]+:?\}\s*:?", stripped) and section in (
            "Achievements",
            "Technical Skills",
            "Extracurriculars",
        ):
            body = re.sub(r"^\\small\s*\\item\s*\{?", "", stripped)
            items.append(Item(n, section, "line", clean(body), raw_line, None))
    return items


def coverable(items: list[Item]) -> list[Item]:
    return [i for i in items if i.kind in COVERABLE]


# --------------------------------------------------------------------------- reorder-only

_STRUCTURAL = re.compile(
    r"^\\(section\{[^}]*\}|resumeSubHeadingListStart|resumeSubHeadingListEnd|"
    r"resumeItemListStart|resumeItemListEnd)\s*$"
)


@dataclass
class ReorderReport:
    ok: bool
    new_lines: list[tuple[int, str]] = field(default_factory=list)  # (line, text) not in parent
    allowed_new: list[tuple[int, str]] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # parent content lines not in derived
    markup_changes: list[tuple[int, str]] = field(default_factory=list)


def _content_key(line: str) -> str:
    if line.strip().startswith("%"):
        return ""
    return clean(line)


def reorder_only(parent_tex: str, derived_tex: str, allowed_new_lines: list[str]) -> ReorderReport:
    """A derived variant may reorder or drop the parent's lines. New wording is allowed only
    for lines listed in `allowed_new_lines` (compared stripped). Structural lines (section
    titles, list start/end) may repeat if the parent has them."""
    p_lines = [ln.rstrip("\r") for ln in parent_tex.replace("\r\n", "\n").split("\n")]
    d_lines = [ln.rstrip("\r") for ln in derived_tex.replace("\r\n", "\n").split("\n")]
    allowed = {a.strip() for a in allowed_new_lines}
    p_raw = {ln.strip() for ln in p_lines if ln.strip()}
    p_content = Counter(k for k in map(_content_key, p_lines) if k)
    used: Counter[str] = Counter()
    rep = ReorderReport(ok=True)
    for n, ln in enumerate(d_lines, start=1):
        s = ln.strip()
        if not s:
            continue
        if s in allowed:
            rep.allowed_new.append((n, s))
            continue
        if _STRUCTURAL.match(s) and s in p_raw:
            used[_content_key(ln)] += 1
            continue
        key = _content_key(ln)
        if not key:
            if s not in p_raw:
                rep.markup_changes.append((n, s))
            continue
        if used[key] < p_content[key]:
            used[key] += 1
            if s not in p_raw:
                rep.markup_changes.append((n, s))
        else:
            rep.new_lines.append((n, s))
    for key, count in p_content.items():
        if used[key] < count and not any(key == _content_key(a) for a in allowed):
            rep.dropped.append(key)
    # markup-only differences on content lines are fine (e.g. "\\" moved); unknown pure-markup
    # lines are not: they could change what renders.
    pure_markup_unknown = [(n, s) for n, s in rep.markup_changes if not _content_key(s)]
    rep.ok = not rep.new_lines and not pure_markup_unknown
    return rep

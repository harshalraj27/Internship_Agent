"""Can software read this resume, and is everything in it visible? (SPEC §4.5)

`check()` returns (failures, notes). A failure blocks approval. The expected text comes from the
.tex, so a heading, date, bullet or skill that is missing or out of order in the PDF is a failure.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from pypdf import PdfReader

from ia.profile import resume_tex

_OK_CHARS = set("–—•·’‘“”−")
_MIN_PT = 4.0


def _squash(s: str) -> str:
    """Letters, digits and + # % only: line breaks, hyphenation and separators don't matter."""
    return re.sub(r"[^a-z0-9+#%]", "", s.lower())


def _expected(tex: str) -> list[str]:
    """The resume's text in reading order: section titles and every claim-bearing line."""
    sections = [(n, resume_tex.clean(m.group(1))) for n, ln in enumerate(tex.split("\n"), 1)
                if (m := re.match(r"\s*\\section\{([^}]*)\}", ln))]  # fmt: skip
    out = [(n, 0, t) for n, t in sections]
    for i in resume_tex.parse(tex):
        # a project heading has a link word between its name and its tools
        parts = i.text.split(" | ", 1) if i.kind == "project_heading" else [i.text]
        out += [(i.line, 1 + k, p) for k, p in enumerate(parts)]
    return [t for _, _, t in sorted(out)]


def order_errors(text: str, tex: str, tool: str) -> list[str]:
    hay, pos, errs = _squash(text), 0, []
    for want in _expected(tex):
        at = hay.find(_squash(want), pos)
        if at < 0:
            errs.append(f"{tool}: missing, split or out of order: {want[:90]!r}")
        else:
            pos = at + len(_squash(want))
    return errs


def _scale(m) -> float:  # noqa: ANN001
    return abs(m[0] * m[3] - m[1] * m[2]) ** 0.5


def hidden_text(reader: PdfReader) -> list[str]:
    """Text drawn invisible, near-white, tiny or off the page, transparency and hidden metadata.
    shortcut: text covered by a shape or image is not detected; the owner looks at the page."""
    found: set[str] = set()
    for page in reader.pages:
        st = {"mode": 0, "white": False, "size": 0.0}
        stack: list[dict] = []
        box = page.mediabox

        def visit(op, args, cm, tm, st=st, stack=stack, box=box) -> None:  # noqa: ANN001
            if op == b"q":
                stack.append(dict(st))
            elif op == b"Q" and stack:
                st.update(stack.pop())
            elif op == b"Tr":
                st["mode"] = int(args[0])
            elif op == b"Tf":
                st["size"] = float(args[1])
            elif op in (b"g", b"rg", b"k", b"sc", b"scn"):
                v = [float(a) for a in args if isinstance(a, int | float)]
                st["white"] = bool(v) and (
                    max(v) <= 0.1 if len(v) == 4 else min(v) >= 0.9
                )
            elif op in (b"Tj", b"TJ", b"'", b'"'):
                if st["mode"] in (3, 7):
                    found.add("invisible text (render mode)")
                if st["white"]:
                    found.add("white or near-white text")
                if st["size"] * _scale(tm) * _scale(cm) < _MIN_PT:
                    found.add(f"text smaller than {_MIN_PT:g} pt")
                x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                if not (box.left <= x <= box.right and box.bottom <= y <= box.top):
                    found.add("text outside the page")

        page.extract_text(visitor_operand_before=visit)
        res = page.get("/Resources", {}).get_object()
        for gs in (res.get("/ExtGState") or {}).values():
            if min(float(gs.get_object().get(k, 1)) for k in ("/ca", "/CA")) < 1:
                found.add("transparent content")
    meta = reader.metadata or {}
    found |= {f"hidden metadata {k}" for k in ("/Keywords", "/Subject") if meta.get(k)}
    return sorted(found)


def check(pdf: Path, tex: str) -> tuple[list[str], list[str]]:
    reader = PdfReader(str(pdf))
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    fails: list[str] = []
    notes: list[str] = []
    if len(reader.pages) != 1:
        fails.append(f"{len(reader.pages)} pages, expected 1")
    if not text.strip():
        return [*fails, "no text layer"], notes
    fails += order_errors(text, tex, "pypdf")
    if odd := sorted({c for c in text if ord(c) > 126 and c not in _OK_CHARS}):
        fails.append(f"stray characters in the text: {odd}")
    uris: set[str] = set()
    for page in reader.pages:
        fonts = page["/Resources"].get_object().get("/Font") or {}
        for f in fonts.get_object().values():
            if "/ToUnicode" not in f.get_object():
                fails.append(f"font without a text mapping: {f.get_object().get('/BaseFont')}")
        for a in page.get("/Annots") or []:
            uris.add(str(a.get_object().get("/A", {}).get("/URI")))
    body = tex.split("\\begin{document}", 1)[-1]
    for url in re.findall(r"\\href\{([^{}]*)\}", body):
        if url not in uris:
            fails.append(f"link missing: {url}")
        if url.startswith("mailto:") and _squash(url[7:]) not in _squash(text):
            fails.append("the email address is not readable as text")
    fails += [f"hidden content: {h}" for h in hidden_text(reader)]

    exe = shutil.which("pdftotext")
    if exe is None:
        notes.append("pdftotext is not on PATH: checked with one text extractor only")
    else:
        r = subprocess.run([exe, "-enc", "UTF-8", str(pdf), "-"], capture_output=True, timeout=60)
        fails += ([f"pdftotext failed (exit {r.returncode})"] if r.returncode else
                  order_errors(r.stdout.decode("utf-8", "replace"), tex, "pdftotext"))  # fmt: skip
    if re.search(r", UK\b", text):
        notes.append('a location ends in ", UK": software may read it as United Kingdom')
    return fails, notes

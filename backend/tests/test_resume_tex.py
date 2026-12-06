"""Resume parser and the reorder-only check (SYNTHETIC resume)."""

from ia.profile import resume_tex
from tests.profile_env import SYNTHETIC_RESUME

ALIASES = {"widget-tracker": ["Widget Tracker"]}


def test_parse_finds_every_claim_bearing_line_with_line_numbers():
    items = resume_tex.parse(SYNTHETIC_RESUME.replace("\n", "\r\n"), ALIASES)
    got = [(i.line, i.kind, i.project_id, i.text) for i in items]
    assert got == [
        (7, "headline", None, "Data | Systems"),
        (
            12,
            "subheading",
            None,
            "Example University | July 2024 – June 2028 | B.Tech in Testing | CGPA: 9.10/10.0",
        ),
        (21, "project_heading", "widget-tracker", "Widget Tracker | Python, Docker"),
        (
            24,
            "bullet",
            "widget-tracker",
            "Built a FastAPI service that tracked widgets with a 42-test pytest suite.",
        ),
        (25, "bullet", "widget-tracker", "Reached 90% accuracy on the widget benchmark."),
        (31, "line", None, "Contest: Ranked 12 among 300+ teams."),
        (37, "line", None, "Languages: Python, C"),
        (38, "line", None, "Tools: Docker, Git"),
    ]
    assert len(resume_tex.coverable(items)) == 7  # the headline is a label, not a claim


def _lines():
    return SYNTHETIC_RESUME.split("\n")


def test_reorder_only_accepts_moves_trims_and_allowed_headline():
    lines = _lines()
    # move the two skill lines (with their line terminators swapped: markup only)
    i = lines.index(r"\textbf{Languages:} Python, C\\")
    lines[i], lines[i + 1] = r"\textbf{Tools:} Docker, Git\\", r"\textbf{Languages:} Python, C}"
    new_head = r"    \small \textbf{Systems | Data} \\ \vspace{1pt}"
    lines[lines.index(r"    \small \textbf{Data | Systems} \\ \vspace{1pt}")] = new_head
    lines.remove(r"\resumeItem{Reached \textbf{90\%} accuracy on the widget benchmark.}")  # trim
    rep = resume_tex.reorder_only(SYNTHETIC_RESUME, "\n".join(lines), [new_head])
    assert rep.ok, rep
    assert rep.allowed_new and len(rep.markup_changes) == 2
    assert "Reached 90% accuracy on the widget benchmark." in rep.dropped


def test_reorder_only_catches_an_edited_word():
    edited = SYNTHETIC_RESUME.replace("tracked widgets", "tracked all widgets")
    rep = resume_tex.reorder_only(SYNTHETIC_RESUME, edited, [])
    assert not rep.ok
    assert rep.new_lines and "tracked all widgets" in rep.new_lines[0][1]


def test_reorder_only_catches_a_new_markup_line_and_duplicated_content():
    lines = _lines()
    lines.insert(5, r"\renewcommand{\baselinestretch}{0.8}")  # changes rendering, not wording
    rep = resume_tex.reorder_only(SYNTHETIC_RESUME, "\n".join(lines), [])
    assert not rep.ok
    bullet = r"\resumeItem{Reached \textbf{90\%} accuracy on the widget benchmark.}"
    duplicated = SYNTHETIC_RESUME.replace(bullet, bullet + "\n" + bullet)
    assert not resume_tex.reorder_only(SYNTHETIC_RESUME, duplicated, []).ok


def test_clean_handles_nested_macros_and_escapes():
    raw = r"\textbf{Agentic} \href{https://x}{\small\faGithub} $|$ \emph{C++, 30/40 (75\%)}"
    assert resume_tex.clean(raw) == "Agentic | C++, 30/40 (75%)"

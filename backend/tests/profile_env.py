"""SYNTHETIC profile environment for Phase 1 tests.

Everything here is invented for unit tests ("Test Person", "Widget Tracker"). The owner's real
resume, projects and repos are personal data and are never used as committed fixtures.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ia.core.config import REPO_ROOT, Config

SYNTHETIC_RESUME = r"""% SYNTHETIC resume for tests
\documentclass{article}
\newcommand{\resumeItem}[1]{\item #1}
\begin{document}
\begin{center}
    {\Huge \scshape Test Person} \\ \vspace{2pt}
    \small \textbf{Data | Systems} \\ \vspace{1pt}
\end{center}
\section{Education}
\resumeSubHeadingListStart
\resumeSubheading
{Example University}
{July 2024 -- June 2028}
{B.Tech in Testing \hfill CGPA: 9.10/10.0}
{}
\resumeSubHeadingListEnd
%-----------PROJECTS-----------
\section{Projects}
\resumeSubHeadingListStart
\resumeProjectHeading
{\textbf{Widget Tracker} $|$ \emph{Python, Docker}}
{}
\resumeItemListStart
\resumeItem{Built a \textbf{FastAPI} service that tracked widgets with a 42-test pytest suite.}
\resumeItem{Reached \textbf{90\%} accuracy on the widget benchmark.}
\resumeItemListEnd
\resumeSubHeadingListEnd
\section{Achievements}
\begin{itemize}
\small{\item{
\textbf{Contest}: Ranked \textbf{12} among 300+ teams. \\
}}
\end{itemize}
\section{Technical Skills}
\begin{itemize}
\small\item{
\textbf{Languages:} Python, C\\
\textbf{Tools:} Docker, Git}
\end{itemize}
\end{document}
"""

PROJECTS_YAML = """# SYNTHETIC projects for tests (comment must survive `append`)
projects:
  - id: widget-tracker
    name: Widget Tracker
    status: in_progress
    kind: project
    repo: someone/widget-tracker
    on_resume: true
    aliases: [Widget Tracker]
    historical_metrics: ["88.89%"]
    blocked_metrics: ["31/40"]
"""

VARIANTS_YAML = """variants:
  - id: main
    file: main.tex
    role_families: [sde]
"""


def make_profile_cfg(cfg: Config, tmp_path: Path) -> Config:
    """A Config whose config/ and data/ live under tmp_path (never the real repo config)."""
    root = tmp_path / "root with space"
    (root / "config").mkdir(parents=True)
    for name in (
        "settings.example.toml",
        "skills.yaml",
        "scoring.yaml",
        "banned_phrases.txt",
        "comparison_terms.txt",
        "discovery.yaml",
    ):
        shutil.copy(REPO_ROOT / "config" / name, root / "config" / name)
    (root / "config" / "projects.yaml").write_text(PROJECTS_YAML, encoding="utf-8")
    (root / "config" / "variants.yaml").write_text(VARIANTS_YAML, encoding="utf-8")
    pcfg = cfg.model_copy(update={"root": root})
    pcfg.resumes_dir.mkdir(parents=True, exist_ok=True)
    pcfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    (pcfg.resumes_dir / "main.tex").write_bytes(SYNTHETIC_RESUME.replace("\n", "\r\n").encode())
    return pcfg

"""Resume variants: config/variants.yaml, Tectonic compile, PDF comparison, bullet index.

The tool never edits a variant. Compiling writes only to data/candidate/compiled/<id>/, so the
owner's own PDF next to the .tex is never overwritten.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.hashing import normalize_text, sha256_hex
from ia.core.models import ResumeVariant, ResumeVersion, VariantBullet, utcnow
from ia.profile import projects as projects_mod
from ia.profile import resume_tex

# pypdf warns about optional fontTools for the icon fonts; text extraction is fine without it.
logging.getLogger("pypdf").setLevel(logging.ERROR)


class VariantEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    file: str
    owner_pdf: str | None = None
    role_families: list[str] = Field(default_factory=list)
    derived_from: str | None = None
    allowed_new_lines: list[str] = Field(default_factory=list)


class VariantsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: list[VariantEntry]


class VariantError(Exception):
    pass


def load_variants(cfg: Config) -> list[VariantEntry]:
    path = cfg.config_dir / "variants.yaml"
    if not path.exists():
        raise VariantError(f"{path} not found; copy config/variants.example.yaml")
    parsed = VariantsFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    ids = [v.id for v in parsed.variants]
    if len(ids) != len(set(ids)):
        raise VariantError("duplicate variant id in variants.yaml")
    for v in parsed.variants:
        if v.derived_from and v.derived_from not in ids:
            raise VariantError(f"{v.id}: derived_from {v.derived_from!r} is not a variant")
    return parsed.variants


def get_variant(cfg: Config, variant_id: str) -> VariantEntry:
    for v in load_variants(cfg):
        if v.id == variant_id:
            return v
    raise VariantError(f"unknown variant {variant_id!r}")


def tex_hash(text: str) -> str:
    return sha256_hex(normalize_text(text))


# ------------------------------------------------------------------------------ tectonic


def tectonic_exe() -> str | None:
    """Find tectonic on PATH; on Windows also look at the registry PATH (a terminal opened
    before the install has a stale PATH)."""
    found = shutil.which("tectonic")
    if found or sys.platform != "win32":
        return found
    import winreg

    extra: list[str] = []
    for hive, key in (
        (winreg.HKEY_CURRENT_USER, "Environment"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                extra.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            continue
    return shutil.which("tectonic", path=os.pathsep.join(extra))


def pdf_info(path: Path) -> tuple[int, str]:
    reader = PdfReader(str(path))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    return len(reader.pages), text


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.%/-]*", text)


def compare_text(ours: str, owner: str) -> dict:
    a, b = _words(ours), _words(owner)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    only_ours, only_owner = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("replace", "delete"):
            only_ours.append(" ".join(a[i1:i2]))
        if op in ("replace", "insert"):
            only_owner.append(" ".join(b[j1:j2]))
    return {
        "word_similarity": round(sm.ratio(), 4),
        "words_ours": len(a),
        "words_owner": len(b),
        "only_in_ours": only_ours[:20],
        "only_in_owner_pdf": only_owner[:20],
    }


def run_tectonic(tex_path: Path, outdir: Path) -> tuple[Path | None, str]:
    """Compile one .tex into outdir. Returns (pdf or None if it failed, log)."""
    exe = tectonic_exe()
    if exe is None:
        raise VariantError("tectonic not found; see `ia doctor`")
    outdir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [exe, str(tex_path), "--outdir", str(outdir), "--keep-logs"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    pdf = outdir / (tex_path.stem + ".pdf")
    ok = proc.returncode == 0 and pdf.exists()
    return (pdf if ok else None), (proc.stdout or "") + (proc.stderr or "")


@dataclass
class CompileResult:
    version: ResumeVersion
    pdf: Path | None
    stdout_tail: str


def compile_variant(session: Session, cfg: Config, v: VariantEntry) -> CompileResult:
    tex_path = cfg.resumes_dir / v.file
    if not tex_path.exists():
        raise VariantError(f"{tex_path} not found")
    pdf, log = run_tectonic(tex_path, cfg.candidate_dir / "compiled" / v.id)
    ok = pdf is not None
    version = ResumeVersion(
        variant_id=v.id,
        tex_hash=tex_hash(tex_path.read_text(encoding="utf-8")),
        compile_ok=ok,
        log_tail="\n".join(log.strip().splitlines()[-40:]),
    )
    if pdf is not None:
        pages, text = pdf_info(pdf)
        version.pdf_hash = sha256_hex(pdf.read_bytes().hex())
        version.pdf_path = str(pdf)
        version.page_count = pages
        if v.owner_pdf and (cfg.resumes_dir / v.owner_pdf).exists():
            owner = cfg.resumes_dir / v.owner_pdf
            o_pages, o_text = pdf_info(owner)
            version.owner_pdf_hash = sha256_hex(owner.read_bytes().hex())
            version.owner_page_count = o_pages
            version.comparison_json = json.dumps(compare_text(text, o_text))
    session.add(version)
    session.flush()
    return CompileResult(version, pdf, version.log_tail or "")


# ------------------------------------------------------------------------- bullets index


def ingest(session: Session, cfg: Config) -> dict[str, int]:
    """Mirror variants.yaml into resume_variants and (re)index each variant's bullets."""
    aliases = {p.id: p.aliases or [p.name] for p in projects_mod.load(cfg)}
    counts: dict[str, int] = {}
    for v in load_variants(cfg):
        tex = (cfg.resumes_dir / v.file).read_text(encoding="utf-8")
        row = session.get(ResumeVariant, v.id)
        if row is None:
            row = ResumeVariant(id=v.id, file=v.file, role_families_json="[]")
            session.add(row)
        row.file, row.owner_pdf, row.derived_from = v.file, v.owner_pdf, v.derived_from
        row.role_families_json = json.dumps(v.role_families)
        row.tex_hash, row.updated_at = tex_hash(tex), utcnow()
        session.flush()
        session.execute(delete(VariantBullet).where(VariantBullet.variant_id == v.id))
        items = resume_tex.coverable(resume_tex.parse(tex, aliases))
        for i in items:
            session.add(
                VariantBullet(
                    variant_id=v.id,
                    line=i.line,
                    section=i.section,
                    kind=i.kind,
                    project_id=i.project_id,
                    text=i.text,
                    text_hash=i.text_hash,
                )
            )
        counts[v.id] = len(items)
    return counts


def check_derived(cfg: Config, v: VariantEntry) -> resume_tex.ReorderReport | None:
    if not v.derived_from:
        return None
    parent = get_variant(cfg, v.derived_from)
    return resume_tex.reorder_only(
        (cfg.resumes_dir / parent.file).read_text(encoding="utf-8"),
        (cfg.resumes_dir / v.file).read_text(encoding="utf-8"),
        v.allowed_new_lines,
    )


def latest_versions(session: Session) -> dict[str, ResumeVersion]:
    out: dict[str, ResumeVersion] = {}
    for r in session.scalars(select(ResumeVersion).order_by(ResumeVersion.id)):
        out[r.variant_id] = r
    return out

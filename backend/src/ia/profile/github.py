"""Selective, SHA-pinned fetch of a PUBLIC GitHub repo.

1. Three REST calls: repo metadata (default branch), the branch's latest commit (SHA), and
   the recursive tree at that SHA. Conditional requests (ETag / If-None-Match) mean an
   unchanged repo costs no quota on the next sync (GitHub doesn't count 304s).
2. A deterministic selection rule picks the files worth reading (READMEs/docs, results and
   eval summaries, configs, tests, a few key source files) and skips datasets, weights,
   images, archives and anything large. Every skip is listed with its reason.
3. Contents come from raw.githubusercontent.com at the pinned SHA (not counted against the
   API quota) and are cached under data/repos/<owner>__<name>/<sha>/ with a manifest.json.
   A second sync at the same SHA downloads nothing.
4. Large JSON results files get a compact "metrics digest" (JSON path = number) next to them,
   so a claim-extraction batch never has to read a 1.6 MB file.

Auth: unauthenticated by default (60 API calls/hour). If GITHUB_TOKEN is set in .env it is
sent; the gh CLI login is never used.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from ia.core.config import Config
from ia.core.hashing import sha256_hex

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

MAX_FILE = 2_000_000  # anything bigger is skipped
MAX_DOC = 200_000  # READMEs, docs, configs, results summaries
MAX_SOURCE = 60_000  # key source files and tests
MAX_KEY_SOURCES = 25
DIGEST_OVER = 200_000  # JSON results bigger than this get a digest

SKIP_EXT = {
    ".jsonl",
    ".csv",
    ".tsv",
    ".parquet",
    ".arrow",
    ".feather",
    ".pt",
    ".pth",
    ".bin",
    ".safetensors",
    ".ckpt",
    ".pkl",
    ".pickle",
    ".npy",
    ".npz",
    ".h5",
    ".hdf5",
    ".onnx",
    ".gguf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".webp",
    ".pdf",
    ".zip",
    ".gz",
    ".tar",
    ".tgz",
    ".7z",
    ".mp4",
    ".mov",
    ".mp3",
    ".wav",
    ".db",
    ".sqlite",
    ".faiss",
    ".index",
    ".lock",
}
SKIP_DIRS = {
    ".git",
    "node_modules",
    "data",
    "datasets",
    "dataset",
    "weights",
    "checkpoints",
    "models",
    "fixtures",  # test data (benchmark inputs, wrong/right fixes), not the owner's source
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    "chroma_db",
}
DOC_NAMES = re.compile(r"^(readme|changelog|results?|benchmarks?|report|evaluation)[^/]*$", re.I)
RESULTS_HINT = re.compile(r"result|benchmark|eval|metric|report|ablation|summary", re.I)
CONFIG_NAMES = re.compile(
    r"^(pyproject\.toml|requirements[^/]*\.txt|setup\.cfg|setup\.py|package\.json|"
    r"dockerfile[^/]*|docker-compose[^/]*\.ya?ml|compose\.ya?ml|makefile|pytest\.ini|"
    r"tox\.ini|conftest\.py)$",
    re.I,
)
KEY_SOURCE = re.compile(
    r"(?:^|[_-])(main|app|server|api|agent|orchestrat|fsm|state|sandbox|validat|pipeline|memory|"
    r"retriev|rerank|aggregat|stance|decompos|config|eval|benchmark|runner)",
    re.I,
)
SOURCE_EXT = {".py", ".cpp", ".hpp", ".h", ".c", ".ts", ".tsx", ".js", ".go", ".rs", ".java"}


class GitHubError(Exception):
    pass


class RateLimited(GitHubError):
    pass


@dataclass
class TreeFile:
    path: str
    size: int
    blob_sha: str


@dataclass
class Selection:
    selected: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SyncResult:
    repo: str
    sha: str
    commit_date: str | None
    folder: Path
    manifest: dict[str, Any]
    api_calls: int
    quota_calls: int
    not_modified: bool
    downloaded: int
    reused: int


# ------------------------------------------------------------------------------ selection


def _is_test(p: PurePosixPath) -> bool:
    return p.suffix == ".py" and (p.name.startswith("test_") or p.name.endswith("_test.py"))


def classify(f: TreeFile) -> tuple[str | None, str]:
    """Return (category, reason). category None means skipped."""
    p = PurePosixPath(f.path)
    ext = p.suffix.lower()
    if any(part.lower() in SKIP_DIRS for part in p.parts[:-1]):
        return None, "dataset/vendor/build directory"
    if ext in SKIP_EXT:
        return None, f"skipped type {ext}"
    if f.size > MAX_FILE:
        return None, f"too large ({f.size} bytes)"
    name = p.name
    if DOC_NAMES.match(name) or (
        ext in {".md", ".rst"} and (len(p.parts) == 1 or p.parts[0].lower() in {"docs", "doc"})
    ):
        return ("doc", "readme/docs") if f.size <= MAX_DOC else (None, "doc too large")
    if ext == ".json" and RESULTS_HINT.search(f.path):
        return "results", "results/eval file" + (" (digest)" if f.size > DIGEST_OVER else "")
    if ext in {".md", ".txt"} and RESULTS_HINT.search(f.path) and f.size <= MAX_DOC:
        return "results", "results/eval summary"
    if CONFIG_NAMES.match(name):
        return ("config", "config") if f.size <= MAX_DOC else (None, "config too large")
    if _is_test(p):
        return ("test", "test file") if f.size <= MAX_SOURCE else (None, "test too large")
    if ext in SOURCE_EXT and KEY_SOURCE.search(p.stem):
        return (
            ("source", "key source file")
            if f.size <= MAX_SOURCE
            else (
                None,
                "source too large",
            )
        )
    return None, "not selected (rule: docs, results, configs, tests, key sources only)"


def select_files(files: list[TreeFile]) -> Selection:
    sel = Selection()
    key_sources = 0
    for f in sorted(files, key=lambda x: x.path):
        cat, reason = classify(f)
        if cat == "source":
            if key_sources >= MAX_KEY_SOURCES:
                cat, reason = None, f"key source cap ({MAX_KEY_SOURCES}) reached"
            else:
                key_sources += 1
        entry = {"path": f.path, "size": f.size, "blob_sha": f.blob_sha, "reason": reason}
        if cat is None:
            sel.skipped.append(entry)
        else:
            sel.selected.append({**entry, "category": cat})
    return sel


# ------------------------------------------------------------------------------- HTTP


def _headers(cfg: Config) -> dict[str, str]:
    h = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "internship-agent (personal, local)",
    }
    token = cfg.secret("GITHUB_TOKEN")  # .env only; never the gh CLI login
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _rate_limit_message(r: httpx.Response) -> str:
    reset = r.headers.get("x-ratelimit-reset")
    when = ""
    if reset and reset.isdigit():
        when = " It resets at " + datetime.fromtimestamp(int(reset)).strftime("%H:%M") + "."
    return (
        "GitHub API rate limit reached (60 requests/hour without a token)."
        + when
        + " Wait, or add a fine-grained, read-only GITHUB_TOKEN (public repositories) to .env."
    )


class _Api:
    def __init__(self, cfg: Config, client: httpx.Client, etags: dict[str, Any]):
        self.cfg, self.client, self.etags = cfg, client, etags
        self.calls = 0
        self.not_modified = 0  # 304 answers: GitHub does not count them against the quota

    def get(self, path: str) -> tuple[int, Any]:
        """GET an API path with If-None-Match. Returns (status, json or cached json)."""
        headers = _headers(self.cfg)
        cached = self.etags.get(path)
        if cached:
            headers["If-None-Match"] = cached["etag"]
        r = self.client.get(API + path, headers=headers)
        self.calls += 1
        if r.status_code == 304 and cached:
            self.not_modified += 1
            return 304, cached["body"]
        if r.status_code in (403, 429) and (
            r.headers.get("x-ratelimit-remaining") == "0"
            or r.status_code == 429
            or "retry-after" in r.headers  # GitHub's second limit, on bursts
        ):
            raise RateLimited(_rate_limit_message(r))
        if r.status_code == 404:
            raise GitHubError(f"{path}: not found (is the repository public?)")
        if r.status_code != 200:
            raise GitHubError(f"{path}: HTTP {r.status_code}")
        body = r.json()
        if r.headers.get("etag"):
            self.etags[path] = {"etag": r.headers["etag"], "body": body}
        return 200, body


def _repo_dir(cfg: Config, repo: str) -> Path:
    owner, name = repo.split("/", 1)
    return cfg.repos_dir / f"{owner}__{name}"


def _load_json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sync_repo(
    cfg: Config, repo: str, *, client: httpx.Client | None = None, reselect: bool = False
) -> SyncResult:
    """Fetch `repo` at the default branch's latest commit. `reselect` re-applies the selection
    rule to the (ETag-cached) tree of an already cached SHA; cached files are kept."""
    own = client is None
    client = client or httpx.Client(timeout=30.0, follow_redirects=True)
    base = _repo_dir(cfg, repo)
    etag_path = base / "etags.json"
    etags = _load_json(etag_path, {})
    api = _Api(cfg, client, etags)
    try:
        _, meta = api.get(f"/repos/{repo}")
        branch = meta["default_branch"]
        status, commit = api.get(f"/repos/{repo}/commits/{branch}")
        sha = commit["sha"]
        commit_date = commit.get("commit", {}).get("committer", {}).get("date")
        folder = base / sha
        manifest_path = folder / "manifest.json"
        manifest = _load_json(manifest_path, None)
        not_modified = status == 304 and manifest is not None
        if manifest is None or reselect:
            previous = manifest or {}
            _, tree = api.get(f"/repos/{repo}/git/trees/{sha}?recursive=1")
            if tree.get("truncated"):
                raise GitHubError(f"{repo}: tree listing truncated by GitHub; repo too large")
            files = [
                TreeFile(t["path"], int(t.get("size", 0)), t["sha"])
                for t in tree["tree"]
                if t["type"] == "blob"
            ]
            sel = select_files(files)
            manifest = {
                "repo": repo,
                "sha": sha,
                "default_branch": branch,
                "commit_date": commit_date,
                "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "tree_files": len(files),
                "selected": sel.selected,
                "skipped": sel.skipped,
            }
            for key in ("computed", "extra"):
                if key in previous:
                    manifest[key] = previous[key]
        downloaded = reused = 0
        for entry in manifest["selected"]:
            local = folder / "files" / entry["path"]
            entry["local"] = str(local.relative_to(folder).as_posix())
            if local.exists():
                reused += 1
            else:
                r = client.get(f"{RAW}/{repo}/{sha}/{entry['path']}")
                if r.status_code != 200:
                    entry["error"] = f"raw HTTP {r.status_code}"
                    continue
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(r.content)
                downloaded += 1
            entry["content_hash"] = sha256_hex(local.read_bytes().decode("utf-8", "replace"))
            if entry["path"].endswith(".json") and entry["size"] > DIGEST_OVER:
                digest_path = local.with_name(local.name + ".digest.txt")
                if not digest_path.exists():
                    digest_path.write_text(
                        json_metrics_digest(local.read_text(encoding="utf-8", errors="replace")),
                        encoding="utf-8",
                    )
                entry["digest"] = str(digest_path.relative_to(folder).as_posix())
        _save_json(manifest_path, manifest)
        _save_json(etag_path, etags)
        return SyncResult(
            repo=repo,
            sha=sha,
            commit_date=commit_date,
            folder=folder,
            manifest=manifest,
            api_calls=api.calls,
            quota_calls=api.calls - api.not_modified,
            not_modified=not_modified,
            downloaded=downloaded,
            reused=reused,
        )
    finally:
        if own:
            client.close()


def source_ref(repo: str, sha: str, path: str) -> str:
    return f"github:{repo}@{sha}:{path}"


# ------------------------------------------------------------------------- digests / counts

_METRIC_KEY = re.compile(
    r"f1|acc|precision|recall|score|macro|micro|loss|pass|rate|count|total|fixed|success|"
    r"correct|n_|num|alpha|ablation",
    re.I,
)


def json_metrics_digest(text: str, limit: int = 400) -> str:
    """Flatten a JSON document to `path = number` lines, keeping metric-looking keys.
    Deterministic; no AI. Lists longer than 5 items are summarised by their length."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return f"(not valid JSON: {e.msg})\n"
    out: list[str] = []

    def walk(node: Any, path: str) -> None:
        if len(out) >= limit:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            if len(node) > 5 and not all(isinstance(x, (int, float)) for x in node):
                out.append(f"{path} = <list of {len(node)} items>")
                return
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)) and _METRIC_KEY.search(path):
            out.append(f"{path} = {node}")

    walk(data, "")
    header = "# metrics digest (path = value); generated deterministically from the JSON file\n"
    return header + "\n".join(out) + "\n"


@dataclass
class TestCount:
    files: int
    functions: int
    expanded: int  # functions with parametrize cases expanded where resolvable
    unresolved: list[str]  # "path::func: expr" for cases that could not be sized
    per_file: dict[str, int]
    used_sizes: dict[str, int]


def _module_sizes(tree: ast.Module) -> dict[str, int]:
    """Module-level NAME = <list/tuple/dict/set literal> -> its length."""
    sizes: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if isinstance(target, ast.Name) and isinstance(
                value, (ast.List, ast.Tuple, ast.Set, ast.Dict)
            ):
                sizes[target.id] = len(value.keys if isinstance(value, ast.Dict) else value.elts)
    return sizes


def _size_of(expr: ast.expr, sizes: dict[str, int], used: dict[str, int]) -> int | None:
    """Best-effort static size of a parametrize argvalues expression."""
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return len(expr.elts)
    if isinstance(expr, ast.Name):
        if expr.id in sizes:
            used[expr.id] = sizes[expr.id]
            return sizes[expr.id]
        return None
    if isinstance(expr, ast.Call):
        # helper(NAME, ...) / sorted(NAME) / list(NAME) / NAME.items(): size of the first arg
        if isinstance(expr.func, ast.Attribute) and expr.func.attr in ("items", "keys", "values"):
            return _size_of(expr.func.value, sizes, used)
        if expr.args:
            return _size_of(expr.args[0], sizes, used)
        return None
    if isinstance(expr, ast.ListComp) and len(expr.generators) == 1 and not expr.generators[0].ifs:
        return _size_of(expr.generators[0].iter, sizes, used)
    return None


def count_tests(sources: dict[str, str], name_sizes: dict[str, int] | None = None) -> TestCount:
    """Count pytest test functions (module level and in Test* classes) with the AST and expand
    @pytest.mark.parametrize cases where their size is statically known: literals, module-level
    literal constants, simple wrappers/comprehensions over those, or `name_sizes` supplied by
    the caller (e.g. a list built from a data manifest). Anything else is listed in
    `unresolved` and counted as one case. This is a static count, not a pytest collection."""
    functions = expanded = 0
    unresolved: list[str] = []
    used: dict[str, int] = {}
    per_file: dict[str, int] = {}
    for path, text in sorted(sources.items()):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            unresolved.append(f"{path}: syntax error, not counted")
            continue
        sizes = {**(name_sizes or {}), **_module_sizes(tree)}
        candidates: list[ast.stmt] = list(tree.body)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                candidates.extend(node.body)
        n_file = 0
        for node in candidates:
            if not (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name.startswith("test")
            ):
                continue
            functions += 1
            cases = 1
            for dec in node.decorator_list:
                if not (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "parametrize"
                    and len(dec.args) >= 2
                ):
                    continue
                size = _size_of(dec.args[1], sizes, used)
                if size is None:
                    unresolved.append(f"{path}::{node.name}: {ast.unparse(dec.args[1])[:80]}")
                else:
                    cases *= size
            expanded += cases
            n_file += cases
        per_file[path] = n_file
    return TestCount(len(sources), functions, expanded, unresolved, per_file, used)

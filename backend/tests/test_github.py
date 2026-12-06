"""Selective, SHA-pinned repo fetch with respx mocks (no network). SYNTHETIC repo."""

import json
import subprocess

import httpx
import pytest
import respx

from ia.profile import github

REPO = "someone/widget-tracker"
SHA = "a" * 40
TREE = [
    ("README.md", 2_000),
    ("docs/design.md", 1_000),
    ("results/eval_summary.json", 300_000),
    ("data/train.csv", 10_000),
    ("weights/model.safetensors", 50),
    ("big.json", 3_000_000),
    ("runs/log.jsonl", 100),
    ("tests/test_api.py", 900),
    ("pyproject.toml", 400),
    ("src/app.py", 1_500),
    ("src/helpers.py", 1_500),
    ("tests/fixtures/x_app.py", 100),
    ("img/logo.png", 100),
]


def tree_body():
    return {
        "truncated": False,
        "tree": [
            {"path": p, "size": n, "sha": f"b{i}", "type": "blob"} for i, (p, n) in enumerate(TREE)
        ],
    }


def test_selection_rule_keeps_docs_results_configs_tests_key_sources():
    sel = github.select_files([github.TreeFile(p, n, "x") for p, n in TREE])
    chosen = {e["path"]: e["category"] for e in sel.selected}
    assert chosen == {
        "README.md": "doc",
        "docs/design.md": "doc",
        "results/eval_summary.json": "results",
        "tests/test_api.py": "test",
        "pyproject.toml": "config",
        "src/app.py": "source",
    }
    skipped = {e["path"]: e["reason"] for e in sel.skipped}
    assert "dataset" in skipped["data/train.csv"]
    assert (
        "safetensors" in skipped["weights/model.safetensors"]
        or "directory" in skipped["weights/model.safetensors"]
    )
    assert "too large" in skipped["big.json"]
    assert ".jsonl" in skipped["runs/log.jsonl"]
    assert "directory" in skipped["tests/fixtures/x_app.py"]


def mock_repo(router, *, etag_status=200):
    def api(body, etag):
        def handler(request):
            if request.headers.get("if-none-match") == etag:
                return httpx.Response(304)
            return httpx.Response(200, json=body, headers={"etag": etag})

        return handler

    router.get(f"https://api.github.com/repos/{REPO}").mock(
        side_effect=api({"default_branch": "main"}, '"r1"')
    )
    router.get(f"https://api.github.com/repos/{REPO}/commits/main").mock(
        side_effect=api(
            {"sha": SHA, "commit": {"committer": {"date": "2026-01-01T00:00:00Z"}}}, '"c1"'
        )
    )
    tree = router.get(
        f"https://api.github.com/repos/{REPO}/git/trees/{SHA}", params={"recursive": "1"}
    ).mock(side_effect=api(tree_body(), '"t1"'))
    raw = router.get(url__regex=rf"https://raw\.githubusercontent\.com/{REPO}/{SHA}/.*").mock(
        side_effect=lambda r: httpx.Response(
            200,
            content=json.dumps({"macro_f1": 0.62, "rows": list(range(9))}).encode()
            if r.url.path.endswith(".json")
            else b"text",
        )
    )
    return tree, raw


def test_sync_is_pinned_cached_and_second_sync_downloads_nothing(cfg, monkeypatch):
    def no_subprocess(*a, **k):
        raise AssertionError("must not shell out (no gh CLI)")

    monkeypatch.setattr(subprocess, "run", no_subprocess)
    monkeypatch.setenv("GH_TOKEN", "gh-cli-token-must-not-be-used")
    with respx.mock(assert_all_called=False) as router:
        _sync_twice(cfg, router)


def _sync_twice(cfg, router):
    tree, raw = mock_repo(router)
    first = github.sync_repo(cfg, REPO)
    assert first.sha == SHA and first.downloaded == 6 and first.quota_calls == 3
    assert all(f"/{SHA}/" in str(c.request.url) for c in raw.calls)  # every file pinned
    assert all("authorization" not in c.request.headers for c in router.calls)
    manifest = json.loads((first.folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["sha"] == SHA and len(manifest["skipped"]) == 7
    digest = next(e for e in manifest["selected"] if e["path"].endswith(".json"))["digest"]
    assert "macro_f1 = 0.62" in (first.folder / digest).read_text(encoding="utf-8")

    raw_calls = raw.call_count
    second = github.sync_repo(cfg, REPO)
    assert second.downloaded == 0 and second.not_modified and second.quota_calls == 0
    assert raw.call_count == raw_calls and tree.call_count == 1


@respx.mock
def test_rate_limit_gives_a_clear_message(cfg):
    respx.get(f"https://api.github.com/repos/{REPO}").mock(
        return_value=httpx.Response(
            403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1800000000"}
        )
    )
    with pytest.raises(github.RateLimited, match="GITHUB_TOKEN"):
        github.sync_repo(cfg, REPO)


@respx.mock
def test_token_comes_only_from_dotenv_setting(cfg, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "fine-grained-read-only")
    route = respx.get(f"https://api.github.com/repos/{REPO}").mock(return_value=httpx.Response(404))
    with pytest.raises(github.GitHubError, match="public"):
        github.sync_repo(cfg, REPO)
    assert route.calls[0].request.headers["authorization"] == "Bearer fine-grained-read-only"


def test_count_tests_static_with_parametrize():
    src = {
        "tests/test_a.py": (
            "import pytest\nCASES = [1, 2, 3]\n"
            "def test_one(): pass\n"
            "@pytest.mark.parametrize('x', [1, 2])\ndef test_two(x): pass\n"
            "@pytest.mark.parametrize('x', CASES)\ndef test_three(x): pass\n"
            "@pytest.mark.parametrize('x', helper(FROM_DATA))\ndef test_four(x): pass\n"
            "class TestK:\n    def test_m(self): pass\n"
            "def helper_not_a_test(): pass\n"
        )
    }
    tc = github.count_tests(src)
    assert (tc.functions, tc.expanded, len(tc.unresolved)) == (5, 1 + 2 + 3 + 1 + 1, 1)
    tc2 = github.count_tests(src, {"FROM_DATA": 4})
    assert (tc2.expanded, tc2.unresolved) == (1 + 2 + 3 + 4 + 1, [])

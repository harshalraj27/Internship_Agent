"""Start and stop the API and the dashboard without terminals (owner, 2026-12-13).

  up     API: `pythonw -m ia serve` (the approvals poller runs inside it).
         Dashboard: a production build of frontend/ served by `next start` on localhost:3000.
         The build is redone only when a source file is newer than the last build.
         Anything already listening on its port is left alone, so `up` is safe to repeat.
  down   stops only the processes `up` started (PIDs in data/run/), whole process tree.

Both run detached with no console window; output goes to data/logs/{api,web}-<date>.log.
Used by `ia up` / `ia down`, the logon task (schedule.py) and the start of `ia daily`.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
from datetime import date
from pathlib import Path

from ia.core.config import Config

WEB_PORT = 3000
DIST = ".next-prod"  # next.config.ts reads IA_NEXT_DIST; `npm run dev` keeps using .next
NO_WINDOW = 0x08000000 | 0x00000008 | 0x00000200  # CREATE_NO_WINDOW|DETACHED|NEW_PROCESS_GROUP
SOURCES = ("app", "components", "lib", "public", "package.json", "next.config.ts",
           "postcss.config.mjs", "tsconfig.json")  # fmt: skip


def frontend_dir(cfg: Config) -> Path:
    return cfg.root / "frontend"


def listening(port: int, host: str = "localhost") -> bool:
    """`localhost` tries both ::1 and 127.0.0.1: the dashboard listens on ::1 only."""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _log(cfg: Config, name: str):  # noqa: ANN202
    logs = cfg.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    return open(logs / f"{name}-{date.today():%Y%m%d}.log", "a", encoding="utf-8")  # noqa: SIM115


def _pidfile(cfg: Config, name: str) -> Path:
    d = cfg.data_dir / "run"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.pid"


def _newest(paths: list[Path]) -> float:
    newest = 0.0
    for p in paths:
        if p.is_file():
            newest = max(newest, p.stat().st_mtime)
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    newest = max(newest, f.stat().st_mtime)
    return newest


def needs_build(cfg: Config) -> bool:
    fe = frontend_dir(cfg)
    stamp = fe / DIST / "BUILD_ID"
    if not stamp.exists():
        return True
    return _newest([fe / s for s in SOURCES]) > stamp.stat().st_mtime


def build(cfg: Config) -> bool:
    """`npm run build` in frontend/ (blocking). Returns True on success."""
    npm = shutil.which("npm")
    if npm is None:
        return False
    with _log(cfg, "web-build") as log:
        r = subprocess.run([npm, "run", "build"], cwd=frontend_dir(cfg), stdout=log, env=_env(),
                           stderr=subprocess.STDOUT, creationflags=0x08000000)  # fmt: skip
    return r.returncode == 0


def _env() -> dict[str, str]:
    return {**os.environ, "IA_NEXT_DIST": DIST}


def _spawn(cfg: Config, name: str, args: list[str], cwd: Path) -> int:
    log = _log(cfg, name)
    p = subprocess.Popen(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, env=_env(),
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)  # fmt: skip
    _pidfile(cfg, name).write_text(str(p.pid), encoding="utf-8")
    return p.pid


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def up(cfg: Config, *, rebuild: bool = False) -> list[str]:
    out: list[str] = []
    if listening(cfg.api.port, cfg.api.host):
        out.append(f"api: already running on {cfg.api.host}:{cfg.api.port}")
    else:
        pid = _spawn(cfg, "api", [_pythonw(), "-m", "ia", "serve"], cfg.root / "backend")
        out.append(f"api: started (pid {pid}) on {cfg.api.host}:{cfg.api.port}")
    if listening(WEB_PORT):
        out.append(f"dashboard: already running on http://localhost:{WEB_PORT}")
        return out
    fe = frontend_dir(cfg)
    node = shutil.which("node")
    nxt = fe / "node_modules" / "next" / "dist" / "bin" / "next"
    if node is None or not nxt.exists():
        out.append("dashboard: not started (needs Node and `npm install` in frontend/)")
        return out
    if rebuild or needs_build(cfg):
        if not build(cfg):
            out.append("dashboard: build failed, see data/logs/web-build-<date>.log")
            return out
        out.append("dashboard: built")
    pid = _spawn(cfg, "web", [node, str(nxt), "start", "--hostname", "localhost", "--port",
                              str(WEB_PORT)], fe)  # fmt: skip
    out.append(f"dashboard: started (pid {pid}) on http://localhost:{WEB_PORT}")
    return out


def down(cfg: Config) -> list[str]:
    out = []
    for name in ("web", "api"):
        pf = _pidfile(cfg, name)
        if not pf.exists():
            out.append(f"{name}: not started by `ia up`")
            continue
        pid = pf.read_text(encoding="utf-8").strip()
        r = subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, text=True)
        pf.unlink(missing_ok=True)
        out.append(f"{name}: stopped (pid {pid})" if r.returncode == 0
                   else f"{name}: pid {pid} was not running")  # fmt: skip
    return out


def ensure_up(cfg: Config) -> list[str]:
    """Best effort (the daily run calls this): never raises."""
    if os.environ.get("IA_NO_AUTOSTART"):
        return ["autostart disabled (IA_NO_AUTOSTART)"]
    try:
        return up(cfg)
    except Exception as e:  # noqa: BLE001 - the daily run must not fail because of this
        return [f"autostart failed: {e}"]


def reconnect_gmail(cfg: Config) -> int:
    """Start `ia gmail auth` in the background: it opens Google's consent page in the owner's
    browser and stores the new token. Returns the pid (log: data/logs/gmail-auth-<date>.log)."""
    args = [_pythonw(), "-m", "ia", "gmail", "auth"]
    return _spawn(cfg, "gmail-auth", args, cfg.root / "backend")


def open_form(cfg: Config, app_id: int) -> int:
    """Start `ia apply fill <id>` in the background: a visible browser the owner takes over."""
    args = [_pythonw(), "-m", "ia", "apply", "fill", str(app_id)]
    return _spawn(cfg, "apply-form", args, cfg.root / "backend")

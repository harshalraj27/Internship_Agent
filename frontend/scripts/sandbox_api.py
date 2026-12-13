"""Sandbox API for UI checks: a COPY of data/ (database snapshot, candidate files, Gmail token),
port 8100, origin localhost:3100 allowed, and no approvals poller or sender threads.
Approve / undo / opened change only the copy; nothing can be sent (send_due never runs).

usage (from backend/): uv run python ../frontend/scripts/sandbox_api.py <copy-dir>
"""

import os
import shutil
import sqlite3
import sys
from pathlib import Path

copy = Path(sys.argv[1]).resolve()
real = Path(__file__).resolve().parents[2] / "data"
if not (copy / "ia.db").exists():
    copy.mkdir(parents=True, exist_ok=True)
    src, dst = sqlite3.connect(real / "ia.db"), sqlite3.connect(copy / "ia.db")
    src.backup(dst)  # consistent snapshot, WAL included
    src.close(), dst.close()
    for d in ("candidate", "secrets", "Resumes"):
        if (real / d).exists():
            shutil.copytree(real / d, copy / d, dirs_exist_ok=True)
os.environ["IA_DATA_DIR"] = str(copy)

import uvicorn  # noqa: E402

from ia.api.app import create_app  # noqa: E402
from ia.core.config import get_config  # noqa: E402

cfg = get_config()
assert Path(cfg.data_dir).resolve() == copy, cfg.data_dir  # never the real data
cfg.api.allowed_origins += ["http://localhost:3100", "http://127.0.0.1:3100"]
uvicorn.run(create_app(cfg), host="127.0.0.1", port=8100)

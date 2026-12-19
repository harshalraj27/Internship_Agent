"""`ia up` must see a dashboard that is already running (it listens on ::1 only)."""

from __future__ import annotations

import socket

import pytest

from ia import runner


@pytest.mark.parametrize(
    ("family", "addr"), [(socket.AF_INET6, "::1"), (socket.AF_INET, "127.0.0.1")]
)
def test_up_leaves_a_running_dashboard_alone(cfg, monkeypatch, family, addr):
    started = []
    monkeypatch.setattr(runner, "_spawn", lambda _, name, *a: started.append(name) or 1)
    monkeypatch.setattr(runner, "build", lambda _: True)
    with socket.socket(family, socket.SOCK_STREAM) as web:
        web.bind((addr, 0))
        web.listen()
        port = web.getsockname()[1]
        monkeypatch.setattr(runner, "WEB_PORT", port)
        out = runner.up(cfg)
    assert "web" not in started and any("dashboard: already running" in line for line in out)
    assert not runner.listening(port)  # closed again

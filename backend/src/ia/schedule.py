"""Windows Task Scheduler entries for this user (Phase 4 step 6). Nothing runs as admin and no
password is stored: tasks run only while the owner is logged on (InteractiveToken).

  InternshipAgentDaily      `ia daily` every day at daily.schedule_time (08:30 local)
  InternshipAgentApprovals  `ia approvals poll` every approvals.schedule_every_minutes
                            (10) between the send window's start and end (09:00-21:00)
Both: StartWhenAvailable (a missed run starts at the next logon), no overlapping instances,
pythonw.exe (no console window); output in data/logs/. The daily task also has WakeToRun
(owner, 2026-12-13): it wakes the PC from sleep, which needs Windows wake timers enabled
in the power plan; it cannot start a PC that is shut down.
  InternshipAgentDashboard  `ia up` at logon: API + dashboard in the background (runner.py)
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from ia.core.config import Config
from ia.discovery import settings as dsettings


@dataclass
class Task:
    name: str
    args: str
    start: str  # HH:MM local
    every_minutes: int | None = None
    until: str | None = None  # HH:MM local (with every_minutes)
    about: str = ""
    wake: bool = False  # WakeToRun: wake the PC from sleep for this task
    at_logon: bool = False  # LogonTrigger instead of the daily CalendarTrigger
    time_limit: str = "PT2H"  # PT0S = no limit (the dashboard runs all day)


def tasks(cfg: Config) -> list[Task]:
    st = dsettings.load(cfg)
    d, a = st.get("daily", {}), st.get("approvals", {})
    out = [Task(d.get("task_name", "InternshipAgentDaily"), "daily",
                d.get("schedule_time", "08:30"),
                about="discovery, contacts, queue, one batch; never sends",
                wake=bool(d.get("wake_to_run", True)))]  # fmt: skip
    if a.get("enabled", True):
        w0, w1 = a.get("send_window", ["09:00", "21:00"])
        out.append(Task(a.get("task_name", "InternshipAgentApprovals"), "approvals poll", w0,
                        int(a.get("schedule_every_minutes", 10)), w1,
                        about="sends only an email you approved by reply"))  # fmt: skip
    w = st.get("dashboard", {})
    if w.get("autostart", True):
        out.append(Task(w.get("task_name", "InternshipAgentDashboard"), "up", "00:00",
                        about="starts the API and the dashboard at logon", at_logon=True,
                        time_limit="PT0S"))  # fmt: skip
    return out


def pythonw() -> Path:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def _duration(start: str, until: str) -> str:
    h0, m0 = map(int, start.split(":"))
    h1, m1 = map(int, until.split(":"))
    mins = (h1 * 60 + m1) - (h0 * 60 + m0)
    return f"PT{mins // 60}H{mins % 60}M"


def task_xml(t: Task, workdir: Path, exe: Path, user: str) -> str:
    rep = ""
    if t.every_minutes and t.until:
        rep = (f"<Repetition><Interval>PT{t.every_minutes}M</Interval>"
               f"<Duration>{_duration(t.start, t.until)}</Duration>"
               "<StopAtDurationEnd>false</StopAtDurationEnd></Repetition>")  # fmt: skip
    trigger = (f"<LogonTrigger><Enabled>true</Enabled><UserId>{escape(user)}</UserId>"
               "<Delay>PT30S</Delay></LogonTrigger>" if t.at_logon else
               f"""<CalendarTrigger>
      <StartBoundary>2026-01-01T{t.start}:00</StartBoundary>
      <Enabled>true</Enabled>{rep}
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>""")  # fmt: skip
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Internship Agent: ia {escape(t.args)} ({escape(t.about)})</Description></RegistrationInfo>
  <Triggers>
    {trigger}
  </Triggers>
  <Principals>
    <Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>{t.time_limit}</ExecutionTimeLimit>
    <WakeToRun>{'true' if t.wake else 'false'}</WakeToRun>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(exe))}</Command>
      <Arguments>-m ia {escape(t.args)}</Arguments>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""  # noqa: E501


def _user() -> str:
    import os

    dom, name = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
    return f"{dom}\\{name}" if dom else name


def install(cfg: Config, scratch: Path) -> list[str]:
    """Create or replace the tasks. Returns one line per task."""
    workdir = Path(__file__).resolve().parents[2]  # backend/
    out = []
    scratch.mkdir(parents=True, exist_ok=True)
    for t in tasks(cfg):
        p = scratch / f"{t.name}.xml"
        p.write_text(task_xml(t, workdir, pythonw(), _user()), encoding="utf-16")
        r = subprocess.run(["schtasks", "/Create", "/TN", t.name, "/XML", str(p), "/F"],
                           capture_output=True, text=True)  # fmt: skip
        p.unlink(missing_ok=True)
        msg = (r.stdout or r.stderr).strip()
        out.append(f"{t.name}: {'OK' if r.returncode == 0 else 'FAILED'} {msg}")
    return out


def remove(cfg: Config) -> list[str]:
    out = []
    for t in tasks(cfg):
        r = subprocess.run(["schtasks", "/Delete", "/TN", t.name, "/F"],
                           capture_output=True, text=True)  # fmt: skip
        why = "removed" if r.returncode == 0 else (r.stderr or r.stdout).strip()
        out.append(f"{t.name}: {why}")
    return out


def status(cfg: Config) -> list[str]:
    out = []
    for t in tasks(cfg):
        r = subprocess.run(["schtasks", "/Query", "/TN", t.name, "/FO", "LIST"],
                           capture_output=True, text=True)  # fmt: skip
        if r.returncode != 0:
            out.append(f"{t.name}: not installed")
            continue
        keep = [ln.strip() for ln in r.stdout.splitlines()
                if ln.split(":")[0].strip() in ("Next Run Time", "Status")]  # fmt: skip
        out.append(f"{t.name}: " + "; ".join(keep))
    return out

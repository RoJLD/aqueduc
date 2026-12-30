"""A fiche collected every day without anybody: one pass that keeps its report, and the Windows task that starts it.

The pass writes ``<folder>/etl/daily.json``: when it ran, whether all was read, and what was missed. The task runs it
with pythonw, which opens no window and gives the pass's own exit code. It holds the path of the fiche, never a key.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from xml.sax.saxutils import escape

from . import feed, fiche

AT = "20:00"
GROUPS = ("companies", "vehicles", "categories", "lists")  # names of the reports' own, not of what is collected
HOUR = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
Call = Callable[[list[str]], tuple[int, str]]


def report_path(root: Path) -> Path:
    return root / feed.OWNER / "daily.json"


def last(root: Path) -> dict:
    """The report of the last pass; empty when there is none, or when it cannot be read."""
    try:
        raw = json.loads(report_path(root).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) and raw.get("v") == 1 else {}
    except (OSError, ValueError):
        return {}


def _faults(said: dict, where: str = "") -> dict[str, str]:
    """Every fault of one collection's report, wherever it is, by the name of what it is about."""
    out: dict[str, str] = {}
    for key, value in said.items():
        if key == "fault":
            out[where.strip()] = str(value)
        elif key == "faults" and isinstance(value, dict):
            out.update({name: str(why) for name, why in value.items()})
        elif isinstance(value, dict):
            out.update(_faults(value, where if key in GROUPS else f"{where} {key}"))
    return out


def run(f: fiche.Fiche, root: Path, live: Callable[[dt.datetime], object], now: dt.datetime,
        env: Mapping[str, str], clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)) -> dict:
    """One pass, and its report written whatever happened: nobody is there to read an error."""
    former = last(root)
    try:
        said, good = fiche.run(f, root, live, now, env)
        missed = {f"{part}: {name}".removesuffix(": "): why for part, got in said.items() if isinstance(got, dict)
                  for name, why in _faults(got).items()}
        if not good and not missed:
            missed = {"prices": "nothing was collected"}
    except feed.SetupError as e:
        good, missed = False, {"setup": str(e)}
    except Exception as e:  # its words may hold anything: only its kind is kept
        good, missed = False, {"program": type(e).__name__}
    good = good and not missed
    report = {"v": 1, "fiche": f.name, "started": feed.stamp(now), "ended": feed.stamp(clock()), "good": good,
              "last_good": feed.stamp(now) if good else former.get("last_good"), "missed": dict(sorted(missed.items()))}
    feed.write_json(report_path(root), report)
    return report


def task_name(f: fiche.Fiche) -> str:
    return f"Aqueduc\\{f.name}"


def task_xml(python: str, path: Path, at: str, user: str) -> str:
    """The task: each day, or as soon as the computer is on again; one pass at a time; while its owner is signed in."""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Aqueduc: one collection a day</Description></RegistrationInfo>
  <Triggers><CalendarTrigger>
    <StartBoundary>2026-01-01T{at}:00</StartBoundary>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
  </CalendarTrigger></Triggers>
  <Principals><Principal id="Author">
    <UserId>{escape(user)}</UserId>
    <LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT3H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{escape(python)}</Command>
    <Arguments>{escape(f'-X utf8 -m aqueduc daily "{path}"')}</Arguments>
  </Exec></Actions>
</Task>
"""


def call(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")  # noqa: S603  a fixed program
    except OSError as e:
        return 1, type(e).__name__
    return p.returncode, (p.stdout + p.stderr).strip()


def _set(name: str, xml: str, ask: Call) -> None:
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "task.xml"
        file.write_text(xml, encoding="utf-16")
        code, why = ask(["schtasks", "/Create", "/TN", name, "/XML", str(file), "/F"])
    if code:
        raise feed.SetupError(f"Windows did not take the task: {why}")


def schedule(path: Path, at: str = AT, *, apply: bool = False, remove: bool = False, ask: Call = call,
             windows: bool = os.name == "nt", python: str = sys.executable,
             env: Mapping[str, str] = os.environ) -> dict:
    """The plan, and where things stand; ``apply`` sets the task, ``remove`` takes it away. The feeds always stay."""
    f, path = fiche.load(path), path.resolve()
    if not HOUR.fullmatch(at):
        raise feed.SetupError("--at takes an hour such as 20:00")
    if f.folder is None and not remove:
        raise feed.SetupError("the fiche needs its folder: a task does not see the HUB_DATA the hub gives its apps")
    if not windows:
        hour, minute = at.split(":")
        line = f"{int(minute)} {int(hour)} * * * {shlex.quote(python)} -m aqueduc daily {shlex.quote(str(path))}"
        return {"changed": False, "note": "not Windows: add this line yourself with crontab -e, or take it away",
                "line": line}
    name = task_name(f)
    there = ask(["schtasks", "/Query", "/TN", name])[0] == 0
    out: dict = {"task": name, "there": there, "changed": False}
    if remove:
        if there:
            code, why = ask(["schtasks", "/Delete", "/TN", name, "/F"])
            if code:
                raise feed.SetupError(f"Windows did not take the task away: {why}")
            out.update(there=False, changed=True)
        return out
    root = fiche.root_of(f, env)
    windowless = Path(python).with_name("pythonw.exe")
    if not windowless.is_file():
        raise feed.SetupError("no pythonw.exe beside this Python: it is what runs a task without a window")
    out.update(would_run=f'{windowless} -X utf8 -m aqueduc daily "{path}"', at=at, last_pass=last(root) or None)
    if apply:
        user = "\\".join(x for x in (env.get("USERDOMAIN"), env.get("USERNAME")) if x)
        _set(name, task_xml(str(windowless), path, at, user), ask)
        out.update(there=True, changed=True)
    else:
        out["note"] = "nothing changed: --apply sets the task at this hour, --remove takes it away"
    return out

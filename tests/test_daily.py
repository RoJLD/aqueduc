"""The daily pass and its task. No test reaches the network; one sets a real task, on the CI's Windows alone."""

import datetime as dt
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from aqueduc import cli, daily, feed, fiche, raw
from test_aqueduc import KEY, NOW, Web, live, read, want

MINE = 'fiche = 1\nname = "pond"\nusage = "personal"\nprices = ["binance:BTC/USDT", "stooq:AAPL.US"]\n'


def go(root, web=None, now=NOW, text=MINE):
    web = web or Web()
    return daily.run(fiche.parse(text), root, lambda at: live(root, web, at), now, {"AQUEDUC_STOOQ_KEY": KEY},
                     clock=lambda: now)


def written(tmp_path, folder=True):
    path = tmp_path / "it's & mine.toml"
    path.write_text(MINE + (f"folder = '''{tmp_path}'''\n" if folder else ""), encoding="utf-8")
    return path


class Windows:
    """schtasks, in memory."""

    def __init__(self, code=0):
        self.tasks, self.code, self.asked = {}, code, []

    def __call__(self, cmd):
        self.asked.append(cmd[1])
        name = cmd[3]
        if cmd[1] == "/Query":
            return (0, "") if name in self.tasks else (1, "not found")
        if self.code:
            return self.code, "access denied"
        if cmd[1] == "/Create":
            self.tasks[name] = Path(cmd[5]).read_text(encoding="utf-16")
        else:
            del self.tasks[name]
        return 0, ""


@pytest.fixture
def python(tmp_path):
    (tmp_path / "pythonw.exe").touch()
    return str(tmp_path / "python.exe")


def test_a_good_pass_keeps_its_report(tmp_path):
    said = go(tmp_path)
    assert said["good"] and said["missed"] == {} and said["last_good"] == said["started"] == feed.stamp(NOW)
    assert json.loads((tmp_path / "etl/daily.json").read_text(encoding="utf-8")) == said == daily.last(tmp_path)


def test_a_pass_that_missed_a_source_says_which_and_since_when(tmp_path):
    go(tmp_path)
    later = NOW + dt.timedelta(days=1)
    said = go(tmp_path, Web(binance=raw.FetchError("down")), later)
    assert not said["good"] and said["last_good"] == feed.stamp(NOW) and said["started"] == feed.stamp(later)
    assert said["missed"] == {"prices: binance:BTC/USDT": "down"}
    assert "binance:BTC/USDT" in read(tmp_path, "personal")


def test_what_stops_the_pass_is_in_the_report_too(tmp_path, monkeypatch):
    def broken(*_):
        raise RuntimeError("a secret")
    monkeypatch.setattr(fiche, "run", broken)
    assert go(tmp_path)["missed"] == {"program": "RuntimeError"}
    assert "secret" not in daily.report_path(tmp_path).read_text(encoding="utf-8")
    monkeypatch.undo()
    feed.write_json(tmp_path / "etl/fiche.json", {"v": 1, "prices": "lake"})
    assert "the fiche lake" in go(tmp_path)["missed"]["setup"]


def test_old_copies_that_stay_are_said(tmp_path):
    (tmp_path / "etl/raw/20200101T000000Z/mine").mkdir(parents=True)
    assert go(tmp_path, text=MINE + "keep_raw_days = 9\n")["missed"] == {"raw": "1 old runs could not be deleted"}


def test_nothing_collected_is_not_a_good_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(fiche, "run", lambda *_: ({"fiche": "pond", "prices": {"faults": {}}}, False))
    assert go(tmp_path)["missed"] == {"prices": "nothing was collected"}


def test_the_faults_are_named_by_what_they_are_about():
    assert daily._faults({"run": "r", "faults": {"wants of garden": "no refs"},
                          "vehicles": {"car:a/b/2007": {"rdw": {"rows": 1}, "ademe": {"fault": "down"}}}}) == {
        "wants of garden": "no refs", "car:a/b/2007 ademe": "down"}
    assert daily._faults({"lists": {"sinoe": {"fault": "late"}}}) == {"sinoe": "late"}


@pytest.mark.parametrize("body", ["{", "[]", '{"v": 2}'])
def test_a_report_that_cannot_be_read_is_no_report(tmp_path, body):
    (tmp_path / "etl").mkdir()
    daily.report_path(tmp_path).write_text(body, encoding="utf-8")
    assert daily.last(tmp_path) == {}


def test_the_plan_changes_nothing_then_the_task_is_set_and_taken_away(tmp_path, python):
    path, system = written(tmp_path), Windows()
    go(tmp_path)

    def do(**more):
        return daily.schedule(path, "07:05", ask=system, windows=True, python=python,
                              env={"USERDOMAIN": "POND", "USERNAME": "frog"}, **more)

    said = do()
    assert not said["there"] and not said["changed"] and said["last_pass"]["good"] and system.asked == ["/Query"]
    assert do(apply=True)["there"]
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    task = ET.fromstring(system.tasks["Aqueduc\\pond"].split("?>", 1)[1])  # noqa: S314  written just above
    assert task.findtext(".//t:Command", namespaces=ns).endswith("pythonw.exe")
    assert task.findtext(".//t:Arguments", namespaces=ns) == f'-X utf8 -m aqueduc daily "{path.resolve()}"'
    assert task.findtext(".//t:StartBoundary", namespaces=ns).endswith("T07:05:00")
    assert task.findtext(".//t:UserId", namespaces=ns) == "POND\\frog"
    assert task.findtext(".//t:StartWhenAvailable", namespaces=ns) == "true"
    assert do(apply=True)["changed"]
    assert do(remove=True) == {"task": "Aqueduc\\pond", "there": False, "changed": True}
    assert not do(remove=True)["changed"]
    assert daily.last(tmp_path)["good"]


def test_what_cannot_be_scheduled_is_refused(tmp_path, python):
    path = written(tmp_path)
    for more, why in (({"at": "24:00"}, "--at"), ({"python": str(tmp_path / "no/python.exe")}, "pythonw"),
                      ({"apply": True, "ask": Windows(1)}, "did not take the task: access")):
        with pytest.raises(feed.SetupError, match=why):
            daily.schedule(path, **{"windows": True, "python": python, "ask": Windows(), **more})
    system = Windows(1)
    system.tasks["Aqueduc\\pond"] = ""
    with pytest.raises(feed.SetupError, match="take the task away"):
        daily.schedule(path, windows=True, python=python, ask=system, remove=True)
    with pytest.raises(feed.SetupError, match="needs its folder"):
        daily.schedule(written(tmp_path, folder=False), windows=True, python=python, ask=Windows())


def test_elsewhere_it_gives_the_line_of_crontab(tmp_path):
    said = daily.schedule(written(tmp_path), "07:05", windows=False, python="/usr/bin/python3")
    assert said["line"].startswith("5 7 * * * /usr/bin/python3 -m aqueduc daily '") and not said["changed"]


def test_a_program_that_is_not_there_is_an_answer():
    assert daily.call(["aqueduc-no-such-program"]) == (1, "FileNotFoundError")
    assert daily.call([sys.executable, "-c", "print('x')"]) == (0, "x")


def test_the_commands(tmp_path, monkeypatch, capsys):
    path = written(tmp_path)
    monkeypatch.setattr(cli, "Live", lambda root, at: live(root, Web(), at))
    monkeypatch.setenv("AQUEDUC_STOOQ_KEY", KEY)
    assert cli.main(["daily", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["good"]
    monkeypatch.setattr(cli, "Live", lambda root, at: live(root, Web(binance=raw.FetchError("down")), at))
    monkeypatch.setattr(sys, "stdout", None)  # as under pythonw
    assert cli.main(["daily", str(path)]) == 1
    monkeypatch.undo()
    monkeypatch.setattr(daily, "schedule", lambda *a, **k: {"a": [str(x) for x in a], **k})
    assert cli.main(["schedule", str(path), "--at", "06:30", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out) == {"a": [str(path), "06:30"], "apply": True, "remove": False}


def test_the_apps_wants_are_collected_by_the_example(tmp_path):
    want(tmp_path, "garden", ["binance:BTC/USDT"])
    text = (Path(__file__).parent.parent / "examples/daily.toml").read_text(encoding="utf-8")
    assert go(tmp_path, text=text)["good"] and "binance:BTC/USDT" in read(tmp_path, "personal")


@pytest.mark.skipif(os.name != "nt" or not os.environ.get("AQUEDUC_TEST_TASK"), reason="sets a real task of Windows")
def test_windows_takes_the_task_and_pythonw_gives_its_exit_code(tmp_path):
    path = tmp_path / "été & co.toml"
    name = f"test-{os.getpid()}"
    text = f"fiche = 1\nname = \"{name}\"\nusage = \"company\"\nprices = [\"ecb:EUR/USD\"]\nfolder = '{tmp_path}'\n"
    path.write_text(text, encoding="utf-8")
    try:
        assert daily.schedule(path, apply=True)["there"]
        assert daily.schedule(path)["there"]
        code, said = daily.call(["schtasks", "/Query", "/TN", f"Aqueduc\\{name}", "/XML"])
        assert code == 0 and "<StartWhenAvailable>true" in said and "pythonw.exe" in said
    finally:
        daily.schedule(path, remove=True)
    assert not daily.schedule(path)["there"]
    # another fiche holds the folder: the pass stops before any source is asked, and says so
    feed.write_json(tmp_path / "etl/fiche.json", {"v": 1, "prices": "lake"})
    windowless = Path(sys.executable).with_name("pythonw.exe")
    done = subprocess.run([windowless, "-X", "utf8", "-m", "aqueduc", "daily", path], timeout=60)  # noqa: S603
    assert done.returncode == 1 and "lake" in daily.last(tmp_path)["missed"]["setup"]

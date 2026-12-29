"""The fiches, on invented answers: no test reaches the network."""

import datetime as dt
import json
from pathlib import Path

import pytest

from aqueduc import cli, feed, fiche, raw
from test_aqueduc import FEED, KEY, NOW, Web, live, read, ticker, want
from test_lists import Web as Lists

HEAD = 'fiche = 1\nname = "pond"\n'
MINE = HEAD + 'usage = "personal"\nprices = ["binance:BTC/USDT"]\n'
FIRM = HEAD + 'usage = "company"\n'


def go(root, text, web=None, now=NOW):
    web = web or Web()
    return fiche.run(fiche.parse(text), root, lambda at: live(root, web, at), now, {"AQUEDUC_STOOQ_KEY": KEY})


def refused(text):
    with pytest.raises(feed.SetupError) as e:
        fiche.parse(text)
    return str(e.value)


def files(root):
    return sorted(p for p in root.rglob("*") if p.is_file())


def test_everything_wrong_is_said_at_once():
    said = refused('fiche = 1\nname = "My Pond"\nusage = "all"\nprices = ["moon:X", "ecb:EUR/USD"]\nlists = ["none"]\n'
                   'apps = 1\nfolder = 2\nschedule = "daily"\n')
    for word in ("name:", "usage:", "'moon:X'", "'none'", "apps:", "folder:", "schedule: not known"):
        assert word in said
    assert "ecb:EUR/USD'" not in said


@pytest.mark.parametrize(("text", "why"), [
    ("fiche = ", "not TOML"), ('name = "pond"', "format 1"), ("fiche = 2", "format 1"), ("fiche = true", "format 1"),
    (HEAD + 'usage = "personal"', "nothing to collect"), (HEAD + 'usage = ["personal"]', "usage:"),
    (HEAD + 'usage = "personal"\nprices = "ecb:EUR/USD"', "prices: a list"),
    (FIRM + f'prices = {[f"ecb:EUR/{i}" for i in range(501)]}', "more than 500"),
    (FIRM + 'prices = ["binance:BTC/EUR"]', "a company may not")])
def test_a_wrong_fiche_is_refused(text, why):
    assert why in refused(text)


def test_a_file_that_is_no_fiche_is_refused(tmp_path):
    path = tmp_path / "f.toml"
    for body, why in ((None, "cannot be read"), (b"\xff\xfe", "UTF-8"), (b"#" * (fiche.MAX_BYTES + 1), "too large")):
        if body is not None:
            path.write_bytes(body)
        with pytest.raises(feed.SetupError, match=why):
            fiche.load(path)
    path.write_bytes(b"\xef\xbb\xbf" + MINE.encode())
    assert fiche.load(path).name == "pond"


def test_the_examples_are_good():
    examples = sorted((Path(__file__).parent.parent / "examples").glob("*.toml"))
    assert [fiche.load(p).name for p in examples] == [p.stem for p in examples] != []


def test_a_fiche_collects_its_own_prices_and_the_apps_when_it_says_so(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    said, good = go(tmp_path, MINE)
    assert good and set(read(tmp_path, "personal")) == {"binance:BTC/USDT"}
    said, good = go(tmp_path, MINE + "apps = true\n")
    assert good and said["prices"]["wanted"] == 2
    assert set(read(tmp_path, "personal")) == {"binance:BTC/USDT", "stooq:AAPL.US"}


def test_a_price_of_the_fiche_is_kept_when_its_source_fails(tmp_path):
    go(tmp_path, MINE)
    said, good = go(tmp_path, MINE, Web(binance=raw.FetchError("down")), NOW + dt.timedelta(days=1))
    assert good and said["prices"]["feeds"]["personal"] == {"collected": 0, "kept": 1}
    assert "binance:BTC/USDT" in read(tmp_path, "personal")


def test_a_company_never_asks_a_personal_source(tmp_path):
    want(tmp_path, "garden", ["binance:BTC/USDT", "ecb:EUR/USD"])
    web, text = Web(), FIRM + "apps = true\n"
    seen = fiche.preview(fiche.parse(text), tmp_path, {})
    assert set(seen["prices"]) == {"ecb"} and "not asked" in seen["notes"][0]
    said, good = go(tmp_path, text, web)
    assert good and "personal use alone" in said["prices"]["faults"]["binance:BTC/USDT"]
    assert all("ecb.europa.eu" in u for u in web.urls) and read(tmp_path, "personal") == {}


def test_a_company_is_given_a_folder_without_personal_prices(tmp_path):
    go(tmp_path, MINE)
    before = (tmp_path / FEED.format("personal")).read_bytes()
    with pytest.raises(feed.SetupError, match="a folder of its own"):
        go(tmp_path, FIRM + 'prices = ["ecb:EUR/USD"]')
    assert (tmp_path / FEED.format("personal")).read_bytes() == before


def test_two_fiches_do_not_erase_each_other_s_prices(tmp_path):
    go(tmp_path, MINE)
    other = MINE.replace("pond", "lake")
    for act in (lambda: go(tmp_path, other), lambda: fiche.preview(fiche.parse(other), tmp_path, {})):
        with pytest.raises(feed.SetupError, match="from the fiche pond"):
            act()
    (tmp_path / "etl" / "fiche.json").write_text("{", encoding="utf-8")
    with pytest.raises(feed.SetupError, match="cannot be read"):
        go(tmp_path, MINE)


def test_a_preview_asks_and_writes_nothing(tmp_path):
    want(tmp_path, "garden", ["stooq:AAPL.US"])
    before = files(tmp_path)
    seen = fiche.preview(fiche.parse(MINE + 'apps = true\nlists = ["dechets/sites"]\n'), tmp_path, {})
    assert files(tmp_path) == before
    assert seen["prices"]["stooq"] == {"usage": "personal", "refs": ["stooq:AAPL.US"]}
    assert seen["lists"]["sinoe"]["rows_held"] == 0 and seen["lists"]["sinoe"]["usage"] == "open"
    assert str(tmp_path / FEED.format("open")) in seen["writes"]
    assert any("AQUEDUC_STOOQ_KEY" in n for n in seen["notes"])


def test_prices_and_lists_of_one_fiche_can_each_be_replayed(tmp_path, monkeypatch, capsys):
    prices, sites = Web(binance=ticker()), Lists()
    said, good = go(tmp_path, MINE + 'lists = ["dechets/sites"]\n',
                    lambda url: (sites if "ademe" in url else prices)(url))
    assert good and said["lists"]["lists"]["sinoe"]["rows"] == 10
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["replay", said["prices"]["run"]]) == 0
    assert json.loads(capsys.readouterr().out)["records"]["personal"][0]["ref"] == "binance:BTC/USDT"
    assert cli.main(["replay", said["lists"]["run"]]) == 0
    assert len(json.loads(capsys.readouterr().out)["records"]["sinoe"]) == 10


def test_the_commands(tmp_path, monkeypatch, capsys):
    path, root = tmp_path / "f.toml", tmp_path / "data"
    root.mkdir()
    monkeypatch.delenv("HUB_DATA", raising=False)
    path.write_text(MINE, encoding="utf-8")
    assert cli.main(["check", str(path)]) == 0
    assert cli.main(["preview", str(path)]) == 2 and "HUB_DATA is not set" in capsys.readouterr().err
    path.write_text(MINE + "folder = 'data'\n", encoding="utf-8")
    assert cli.main(["preview", str(path)]) == 2 and "folder must be a full path" in capsys.readouterr().err
    path.write_text(MINE + f"folder = '{root}'\n", encoding="utf-8")
    assert cli.main(["preview", str(path)]) == 0 and files(root) == []
    web = Web()
    monkeypatch.setattr(cli, "Live", lambda r, now: raw.Live(r, now, get=web))
    assert cli.main(["run", str(path)]) == 0
    web.answers = dict.fromkeys(web.answers, raw.FetchError("down"))
    assert cli.main(["run", str(path)]) == 1
    capsys.readouterr()
    monkeypatch.setenv("HUB_DATA", str(root))
    assert cli.main(["run"]) == 2 and "from the fiche pond" in capsys.readouterr().err


def old_run(root, name, *more):
    folder = root / "etl/raw" / name
    folder.mkdir(parents=True)
    for file in ("0000.bin", "index.json", *more):
        (folder / file).write_text("{}")
    return folder


def test_the_raw_copies_are_kept_as_long_as_the_fiche_says(tmp_path):
    past, recent = (old_run(tmp_path, (NOW - dt.timedelta(days=d)).strftime("%Y%m%dT%H%M%SZ")) for d in (31, 29))
    other = tmp_path / "etl/raw/notes"
    other.mkdir()
    said, _ = go(tmp_path, MINE)
    assert "raw" not in said and past.exists()
    text = MINE + "keep_raw_days = 30\n"
    assert "older than 30 days" in " ".join(fiche.preview(fiche.parse(text), tmp_path, {})["notes"]) and past.exists()
    said, good = go(tmp_path, text, now=NOW + dt.timedelta(seconds=5))
    assert good and said["raw"] == {"deleted": 1}
    assert not past.exists() and recent.exists() and other.exists() and "binance:BTC/USDT" in read(tmp_path, "personal")


def test_what_is_not_a_raw_copy_is_never_deleted(tmp_path):
    mine = old_run(tmp_path, "20200101T000000Z", "mine.txt")
    old_run(tmp_path, "20209901T000000Z")
    said, good = go(tmp_path, MINE + "keep_raw_days = 1\n")
    assert not good and said["raw"] == {"deleted": 0, "fault": "2 old runs could not be deleted"}
    assert len(files(mine)) == 3


@pytest.mark.parametrize("days", ["0", "-1", "true", '"30"', "1.5", "4000"])
def test_a_wrong_number_of_days_is_refused(days):
    assert "keep_raw_days:" in refused(MINE + f"keep_raw_days = {days}\n")

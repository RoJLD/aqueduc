"""The readers inside another app, on invented answers: no common folder, no setting, no network."""

import datetime as dt
import json
import subprocess
import sys

import pytest

import aqueduc
from aqueduc import embed, raw
from test_aqueduc import ISIN, KEY, NOW, Web, ticker, trade, trades

BTC, USD, SHARE = "binance:BTC/USDT", "ecb:EUR/USD", f"euronext:PAR.{ISIN}"
FILE = trades(trade("2026-12-04T16:35:00.000000Z", "12.5"))
DOWN = raw.FetchError("down")


@pytest.fixture(autouse=True)
def _alone(monkeypatch):
    for name in ("HUB_DATA", "AQUEDUC_STOOQ_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(raw.urllib.request, "urlopen", lambda *a, **k: pytest.fail("the network"))


def ask(refs, web, now=NOW, personal=True, **more):
    return aqueduc.prices(refs, personal=personal,
                          web=aqueduc.Direct(get=web, clock=lambda: now, sleep=lambda s: None), **more)


def test_an_app_alone_reads_each_source_and_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    got = ask([USD, BTC, SHARE, "stooq:AAPL.US"], Web(EQUITIES=FILE), stooq_key=KEY)
    assert got.faults == {}
    assert {ref: (r["price"], r["currency"], r["usage"]) for ref, r in got.records.items()} == {
        USD: (1.09, "USD", "open"), BTC: (60000.1, "USDT", "personal"), SHARE: (12.5, "EUR", "personal"),
        "stooq:AAPL.US": (210.5, "USD", "personal")}
    assert list(tmp_path.iterdir()) == []


def test_only_the_sources_of_the_references_are_asked():
    web = Web()
    ask([BTC], web)
    assert len(web.urls) == 1 and "binance" in web.urls[0]


def test_a_use_that_is_not_personal_asks_the_open_sources_alone(tmp_path):
    ask([BTC], Web(), cache=tmp_path)
    web = Web()
    got = ask([USD, BTC, SHARE], web, personal=False, cache=tmp_path)
    assert list(got.records) == [USD] and set(got.faults) == {BTC, SHARE}
    assert len(web.urls) == 1 and "ecb" in web.urls[0]


def test_the_use_has_to_be_said():
    with pytest.raises(TypeError, match="personal"):
        aqueduc.prices([USD])


def test_what_was_read_is_kept_until_the_source_may_say_something_new(tmp_path):
    refs, web = [USD, BTC, SHARE], Web(EQUITIES=FILE)
    first = ask(refs, web, cache=tmp_path)

    def asked(**later):
        web.urls.clear()
        assert ask(refs, web, now=NOW + dt.timedelta(**later), cache=tmp_path).records.keys() == first.records.keys()
        return [next(k for k in ("ecb", "binance", "euronext") if k in u) for u in web.urls]

    assert asked(minutes=4) == []
    assert asked(minutes=6) == ["binance"]
    assert asked(hours=2) == ["ecb", "binance"]
    assert "euronext" not in asked(days=2)  # Monday morning: no trading day ended since Saturday
    assert "euronext" in asked(days=2, hours=12)


def test_a_title_without_a_trade_is_not_downloaded_again_at_each_page(tmp_path):
    web = Web(euronext=trades())
    for _ in range(2):
        assert "no trade" in ask([SHARE], web, cache=tmp_path).faults[SHARE]
    assert len(web.urls) == 2  # the shares, then the funds, once


def test_a_source_that_fails_leaves_its_last_price_a_week_and_is_asked_again(tmp_path):
    ask([BTC], Web(), cache=tmp_path)
    web = Web(binance=DOWN)
    later = NOW + dt.timedelta(days=3)
    for _ in range(2):
        got = ask([BTC], web, now=later, cache=tmp_path)
        assert got.faults == {BTC: "down"} and got.records[BTC]["event_time"] == "2026-12-05T06:00:00Z"
    assert len(web.urls) == 1
    assert ask([BTC], web, now=NOW + dt.timedelta(days=8), cache=tmp_path).records == {}
    after = later + dt.timedelta(minutes=2)
    assert ask([BTC], Web(), now=after, cache=tmp_path).faults == {}


def test_every_reference_asked_for_is_answered_or_explained():
    refs = [USD, "ecb:EUR/SEK", "binance:BTC", "euronext:XXX.FR0000000001", "stooq:AAPL.US", "other:X", "x"]
    got = ask(refs, Web(**{"ecb.europa.eu": DOWN}))
    assert got.records == {} and set(got.faults) == set(refs) and got.faults[USD] == "down"


def test_a_price_of_a_moment_after_the_call_began_is_returned():
    times = iter(NOW + dt.timedelta(seconds=s) for s in range(99))
    web = Web(binance=ticker(at=NOW + dt.timedelta(seconds=1)))
    got = aqueduc.prices([BTC], personal=True, web=aqueduc.Direct(get=web, clock=lambda: next(times)))
    assert got.faults == {} and got.records[BTC]["event_time"] == "2026-12-05T06:00:01Z"


def test_a_price_too_old_is_not_returned_and_is_said():
    got = ask([BTC], Web(binance=ticker(at=NOW - dt.timedelta(days=8))))
    assert got.records == {} and got.faults == {BTC: "its last price is more than 7 days old"}


def test_a_source_that_breaks_never_breaks_the_app(monkeypatch):
    def broken(*a):
        raise RuntimeError(KEY)
    monkeypatch.setattr(embed.ALL[1], "collect", broken)
    got = ask([USD, BTC], Web())
    assert list(got.records) == [USD] and got.faults == {BTC: "unexpected answer (RuntimeError)"}


@pytest.mark.parametrize("broken", ["", "[]", '{"by": "0.0.1", "read": {}}', "entry", "record"])
def test_a_cache_it_cannot_use_is_read_again(tmp_path, broken):
    ask([BTC], Web(), cache=tmp_path)
    path = tmp_path / embed.CACHE
    kept = json.loads(path.read_text(encoding="utf-8"))
    if broken == "entry":
        del kept["read"][BTC]["answered"]
    elif broken == "record":
        kept["read"][BTC]["record"] = {}
    path.write_text(json.dumps(kept) if broken in ("entry", "record") else broken, encoding="utf-8")
    web = Web()
    assert ask([BTC], web, cache=tmp_path).records[BTC]["price"] == 60000.1 and len(web.urls) == 1


def test_a_folder_it_cannot_write_costs_no_price(tmp_path):
    (tmp_path / "file").write_text("x", encoding="utf-8")
    assert ask([BTC], Web(), cache=tmp_path / "file").faults == {}


def test_the_key_is_not_in_the_cache(tmp_path):
    web = Web()
    ask(["stooq:AAPL.US"], web, stooq_key=KEY, cache=tmp_path)
    assert KEY in web.urls[0] and KEY not in (tmp_path / embed.CACHE).read_text(encoding="utf-8")


def test_the_readers_need_nothing_but_python():
    """In a bare interpreter: no package of the environment, no setting."""
    code = "import sys; sys.path.insert(0, sys.argv[1]); import aqueduc; print(aqueduc.__version__)"
    src = str(raw.Path(raw.__file__).parents[1])
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code, src],  # noqa: S603
                          capture_output=True, text=True, check=True)
    assert done.stdout.strip() == aqueduc.__version__

"""The companies' accounts, on invented answers: no test reaches the network."""

import datetime as dt
import json
import urllib.error

import pytest

from aqueduc import accounts, cli, feed, fiche, raw
from aqueduc.sources import sec

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
DAY = dt.timedelta(days=1)
POND, LAKE = "sec:0000000001", "sec:0000000002"
CONTACT = "Pond Watchers pond@example.org"
ENV = {sec.KEY: CONTACT}
FEED = "etl/shared/{}/entreprises/comptes.json"
YEAR = {"start": "2025-01-01", "end": "2025-12-31"}


def fact(val, filed="2026-02-10", accn="A-1", form="10-K", **period):
    return {**(period or YEAR), "val": val, "filed": filed, "accn": accn, "form": form, "fy": 1999, "fp": "Q9"}


def filings(*rows):
    """(day, number, form, whether it has figures)"""
    rows = [(*r, "2026-09-30", f"pond-{r[1]}.htm") for r in rows]
    keys = ("filingDate", "accessionNumber", "form", "isXBRL", "reportDate", "primaryDocument")
    return {"name": "Pond Inc", "tickers": ["POND"], "phone": "555-0100",
            "filings": {"recent": {k: [r[i] for r in rows] for i, k in enumerate(keys)}}}


def report(*facts, cik="0000000001", head=""):
    """An invented report: (concept, context, unit, decimals, value)."""
    def context(name, inside, who=cik):
        return (f'<context id="{name}"><entity><identifier scheme="http://www.sec.gov/CIK">{who}</identifier>'
                f'{inside}</context>')
    quarter = "<startDate>2026-07-01</startDate><endDate>2026-09-30</endDate></period>"
    said = "".join(f'<{c} contextRef="{x}" unitRef="{u}" decimals="{d}">{v}</{c}>' for c, x, u, d, v in facts)
    return (f'{head}<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:us-gaap="http://fasb.org/us-gaap/2026" '
            'xmlns:dei="http://xbrl.sec.gov/dei/2026" xmlns:own="http://pond.example/2026">'
            + context("q", f"</entity><period>{quarter}")
            + context("day", "</entity><period><instant>2026-09-30</instant></period>")
            + context("branch", f"<segment><x/></segment></entity><period>{quarter}")
            + context("other", f"</entity><period>{quarter}", "0000000009")
            + '<unit id="usd"><measure>iso4217:USD</measure></unit><unit id="each"><divide><unitNumerator><measure>'
              'iso4217:USD</measure></unitNumerator><unitDenominator><measure>xbrli:shares</measure></unitDenominator>'
              f'</divide></unit>{said}</xbrl>').encode()


class Web:
    def __init__(self, **concepts):
        self.rules = {"us-gaap": {c: {"units": u} for c, u in (concepts or {"Assets": {"USD": [
            fact(7, end="2025-12-31")]}}).items()}}
        self.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-11-30", "B-1", "8-K", 1))
        self.down, self.asked, self.reports = {}, [], {}

    def __call__(self, url, contact=""):
        self.asked.append((url, contact))
        for part, error in self.down.items():
            if part in url:
                raise error
        if "submissions" in url:
            return json.dumps(self.filings).encode()
        if "Archives" in url:
            if url not in self.reports:
                raise raw.FetchError("www.sec.gov: HTTP 404")
            return self.reports[url]
        return json.dumps({"entityName": "Pond Inc", "facts": self.rules}).encode()


def live(root, web, now=NOW):
    return raw.Live(root, now, get=web, clock=lambda: now, sleep=lambda s: None)


def go(root, web, refs=(POND,), now=NOW, env=ENV):
    said = accounts.run(root, live(root, web, now), now, env, extra=refs, apps=False)
    return said, json.loads((root / FEED.format("open")).read_text(encoding="utf-8"))["records"]


def test_a_figure_says_its_period_its_filing_and_its_concept(tmp_path):
    said, (got,) = go(tmp_path, Web(NetIncomeLoss={"USD": [fact(-12)]}))
    assert got == {
        "record_id": f"{POND}/net_income/USD/2025-01-01_2025-12-31@A-1", "entity_id": POND, "source_family":
        "company.accounts", "event_time": "2025-12-31T00:00:00Z", "available_time": "2026-12-05T06:00:00Z",
        "source": sec.SOURCE, "usage": "open", "ref": POND, "name": "Pond Inc", "figure": "net_income", "value": -12,
        "unit": "USD", "period_start": "2025-01-01", "period_end": "2025-12-31", "days": 365, "filed": "2026-02-10",
        "form": "10-K", "filing": "A-1", "concept": "NetIncomeLoss"}
    assert said["companies"][POND] == {"edition": "2026-02-10 A-1", "rows": 1, "new": True}
    assert not accounts.failed(said)
    assert json.loads((tmp_path / FEED.format("personal")).read_text(encoding="utf-8"))["records"] == []


def test_a_revised_value_stands_beside_the_former_one(tmp_path):
    _, got = go(tmp_path, Web(NetIncomeLoss={"USD": [
        fact(9, "2026-04-01", "A-3", "10-K/A"), fact(10), fact(10, "2026-03-01", "A-2")]}))
    assert [(r["value"], r["filed"]) for r in got] == [(10, "2026-02-10"), (9, "2026-04-01")]


def test_the_first_concept_that_holds_a_period_is_taken(tmp_path):
    before = {"start": "2024-01-01", "end": "2024-12-31"}
    _, got = go(tmp_path, Web(
        Revenues={"USD": [fact(100)]}, RevenuesNetOfInterestExpense={"USD": [fact(90)]},
        RevenueFromContractWithCustomerExcludingAssessedTax={"USD": [fact(80), fact(70, **before)]}))
    assert {(r["period_end"], r["value"], r["concept"][:8]) for r in got} == {
        ("2025-12-31", 100, "Revenues"), ("2024-12-31", 70, "RevenueF")}


def test_what_is_old_unusable_or_of_another_form_is_left_out(tmp_path):
    _, got = go(tmp_path, Web(Unknown={"USD": [fact(1)]}, Assets={"USD": [
        fact(1, end="2019-12-31"), fact(None, end="2024-12-31"), fact(True, end="2024-09-30"),
        fact(2, form="8-K", end="2025-12-31"), fact(3, end="2026-03-31"), fact(4, end="2025-12-31")]}))
    assert [(r["value"], r["days"]) for r in got] == [(4, None)]


def test_the_figures_are_downloaded_only_after_a_new_report(tmp_path):
    web = Web()
    go(tmp_path, web)
    said, got = go(tmp_path, web, now=NOW + DAY)
    assert len(got) == 1 and said["companies"][POND]["new"] is False
    assert [("facts" in url) for url, _ in web.asked] == [False, True, False]
    web.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-12-01", "A-2", "10-Q", 1))
    web.reports[url_of("A-2")] = report()
    assert go(tmp_path, web, now=NOW + 2 * DAY)[0]["companies"][POND]["new"] is True


def test_a_report_whose_figures_are_not_there_yet_is_asked_again(tmp_path):
    web = Web()
    go(tmp_path, web)
    web.filings = filings(("2026-12-05", "A-2", "10-Q", 1))
    said, got = go(tmp_path, web)
    note = said["companies"][POND]["notes"][0]
    assert "filed on 2026-12-05" in note and "HTTP 404" in note and len(got) == 1
    assert not accounts.failed(said)
    asked = len(web.asked)
    web.rules["us-gaap"]["Assets"]["units"]["USD"].append(fact(8, "2026-12-05", "A-2", "10-Q", end="2026-09-30"))
    said, got = go(tmp_path, web, now=NOW + DAY)
    assert len(web.asked) == asked + 2 and len(got) == 2 and "notes" not in said["companies"][POND]
    go(tmp_path, web, now=NOW + 2 * DAY)
    assert len(web.asked) == asked + 3


def url_of(number):
    return f"https://www.sec.gov/Archives/edgar/data/1/{number.replace('-', '')}/pond-{number}_htm.xml"


def test_every_report_the_collection_lacks_is_read_itself(tmp_path):
    web = Web()
    web.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-10-15", "A-2", "10-Q", 1),
                          ("2026-11-01", "A-3", "10-Q", 1))
    web.reports = {url_of("A-2"): report(("us-gaap:Assets", "day", "usd", "-6", "5")), url_of("A-3"): report(
        ("us-gaap:Revenues", "q", "usd", "-8", "8100"), ("us-gaap:Revenues", "q", "usd", "-6", "8090"),
        ("us-gaap:Revenues", "branch", "usd", "INF", "1"), ("us-gaap:Revenues", "other", "usd", "INF", "2"),
        ("own:Revenues", "q", "usd", "INF", "3"), ("us-gaap:NetIncomeLoss", "q", "usd", "x", ""),
        ("us-gaap:EarningsPerShareDiluted", "q", "each", "2", "-2.31"))}
    said, got = go(tmp_path, web)
    new = {(r["filing"], r["figure"]): r for r in got if r["filing"] != "A-1"}
    assert {k: (r["value"], r["unit"], r["days"], r["filed"], r["form"]) for k, r in new.items()} == {
        ("A-2", "assets"): (5, "USD", None, "2026-10-15", "10-Q"),
        ("A-3", "revenue"): (8090, "USD", 92, "2026-11-01", "10-Q"),
        ("A-3", "eps_diluted"): (-2.31, "USD/shares", 92, "2026-11-01", "10-Q")}
    notes = said["companies"][POND]["notes"]
    assert len(notes) == 2 and all("read in the report itself" in n for n in notes)
    asked = len(web.asked)
    go(tmp_path, web, now=NOW + DAY)
    assert len(web.asked) == asked + 1  # read: nothing to ask again before the next report


@pytest.mark.parametrize(("body", "why"), [
    (report(head='<!DOCTYPE x [<!ENTITY a "b">]>'), "not a report"), (b"<html><p></html>", "ParseError")])
def test_a_report_that_cannot_be_read_is_said_and_asked_again(tmp_path, body, why):
    web = Web()
    web.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-11-01", "A-3", "10-Q", 1))
    web.reports = {url_of("A-3"): body}
    said, got = go(tmp_path, web)
    assert why in said["companies"][POND]["notes"][0] and len(got) == 1
    web.filings["filings"]["recent"]["primaryDocument"][1] = "../x.htm"
    assert "another kind" in go(tmp_path, web, now=NOW + DAY)[0]["companies"][POND]["notes"][0]


def test_a_refusal_of_the_reports_does_not_stop_the_collection(tmp_path):
    web = Web()
    web.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-11-01", "A-3", "10-Q", 1))
    web.down = {"www.sec.gov": raw.FetchError("www.sec.gov: HTTP 403", stop=True)}
    said, got = go(tmp_path, web, (POND, LAKE))
    assert {r["ref"] for r in got} == {POND, LAKE} and not accounts.failed(said)
    assert sum("www.sec.gov" in url for url, _ in web.asked) == 1


def test_older_reports_are_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(sec, "MAX_REPORTS", 1)
    web = Web()
    web.filings = filings(("2026-02-10", "A-1", "10-K", 1), ("2026-08-01", "A-2", "10-Q", 1),
                          ("2026-11-01", "A-3", "10-Q", 1))
    web.reports = {url_of("A-3"): report()}
    notes = go(tmp_path, web)[0]["companies"][POND]["notes"]
    assert "holds none" in notes[0] and notes[1].startswith("1 older reports")


def test_a_number_without_a_listed_title_is_said(tmp_path):
    web = Web()
    web.filings["tickers"] = []
    for day in range(2):
        said, got = go(tmp_path, web, now=NOW + day * DAY)
        assert "another company" in said["companies"][POND]["notes"][0] and len(got) == 1


def test_a_company_that_fails_keeps_its_records_a_week_and_leaves_the_others(tmp_path):
    web = Web()
    go(tmp_path, web, (POND, LAKE))
    web.down = {"CIK0000000001": raw.FetchError("down")}
    said, got = go(tmp_path, web, (POND, LAKE), NOW + DAY)
    assert {r["ref"] for r in got} == {POND, LAKE} and accounts.failed(said)
    go(tmp_path, web, (POND, LAKE), NOW + 6 * DAY)
    assert {r["ref"] for r in go(tmp_path, web, (POND, LAKE), NOW + 9 * DAY)[1]} == {LAKE}
    assert {r["ref"] for r in go(tmp_path, web, (LAKE,))[1]} == {LAKE}


def test_once_refused_the_sec_is_asked_nothing_more(tmp_path):
    web = Web()
    web.down = {"data.sec.gov": raw.FetchError("data.sec.gov: HTTP 403", stop=True)}
    said, got = go(tmp_path, web, (POND, LAKE))
    assert len(web.asked) == 1 and got == []
    assert all(c["fault"] == "data.sec.gov: HTTP 403" for c in said["companies"].values())


@pytest.mark.parametrize("contact", ["", "  ", "a\r\nHost: b", "é" * 5])
def test_without_a_usable_contact_nothing_is_asked(tmp_path, contact):
    web = Web()
    said, _ = go(tmp_path, web, env={sec.KEY: contact})
    assert web.asked == [] and sec.KEY in said["companies"][POND]["fault"]


def test_the_contact_is_sent_and_written_nowhere(tmp_path):
    web = Web()
    said, _ = go(tmp_path, web)
    assert {contact for _, contact in web.asked} == {CONTACT}
    kept = [p.read_text(encoding="utf-8") for p in tmp_path.rglob("*") if p.is_file()]
    assert kept and not any("pond@" in text or "555-0100" in text for text in [*kept, json.dumps(said)])


def test_the_contact_goes_into_the_header_and_follows_no_redirection(monkeypatch):
    seen = []

    class Opener:
        def open(self, req, timeout):
            seen.append(req.get_header("User-agent"))
            raise urllib.error.HTTPError(req.full_url, 302, "elsewhere", {}, None)

    handlers = []
    monkeypatch.setattr(raw.urllib.request, "build_opener", lambda *h: handlers.extend(h) or Opener())
    with pytest.raises(raw.FetchError, match=r"^data\.sec\.gov: HTTP 302$"):
        raw.http_get("https://data.sec.gov/x", CONTACT)
    assert seen[0].startswith("aqueduc/") and seen[0].endswith(CONTACT)
    assert handlers[0]().redirect_request(None, None, 302, "", {}, "https://example.org") is None


def test_other_accounting_rules_and_no_report_are_said(tmp_path):
    web = Web()
    web.rules = {"ifrs-full": {}}
    assert "US accounting rules" in go(tmp_path, web)[0]["companies"][POND]["fault"]
    web.filings = filings(("2026-02-10", "A-1", "8-K", 1), ("2026-02-10", "A-2", "10-K", 0))
    assert "no annual or quarterly report" in go(tmp_path, web)[0]["companies"][POND]["fault"]


def test_wrong_references_and_too_many_are_said(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "MAX_REFS", 1)
    said, got = go(tmp_path, Web(), (POND, "sec:1", LAKE))
    assert "ten figures" in said["faults"]["sec:1"] and "more than 1" in said["faults"][LAKE]
    assert {r["ref"] for r in got} == {POND}


def want(root, *refs):
    feed.write_json(root / "pond" / "shared" / "wants" / f"{accounts.TOPIC}.json",
                    {"v": 1, "topic": accounts.TOPIC, "refs": list(refs)})


def test_the_command_reads_what_the_apps_want_and_replays_it(tmp_path, monkeypatch, capsys):
    want(tmp_path, POND)
    web = Web()
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    monkeypatch.setenv(sec.KEY, CONTACT)
    monkeypatch.setattr(cli, "Live", lambda root, now: live(root, web, now))
    assert cli.main(["accounts"]) == 0
    run = json.loads(capsys.readouterr().out)["run"]
    asked = len(web.asked)
    monkeypatch.delenv(sec.KEY)
    assert cli.main(["replay", run]) == 0
    assert len(json.loads(capsys.readouterr().out)["records"][POND]) == 1 and len(web.asked) == asked
    web.down = {"data.sec.gov": raw.FetchError("down")}
    assert cli.main(["accounts"]) == 1


def test_a_fiche_collects_accounts_and_holds_the_folder_for_them(tmp_path, monkeypatch, capsys):
    f = fiche.parse(f'fiche = 1\nname = "pond"\nusage = "company"\naccounts = ["{POND}"]\n')
    seen = fiche.preview(f, tmp_path, {})
    assert seen["accounts"] == [POND] and sec.KEY in seen["notes"][0] and not list(tmp_path.iterdir())
    web = Web()
    said, good = fiche.run(f, tmp_path, lambda at: live(tmp_path, web, at), NOW, ENV)
    assert good and said["accounts"]["companies"][POND]["rows"] == 1 and "prices" not in said
    assert fiche.held_by(tmp_path, "accounts") == "pond" and fiche.held_by(tmp_path) is None
    other = fiche.parse(f'fiche = 1\nname = "lake"\nusage = "company"\naccounts = ["{LAKE}"]\n')
    with pytest.raises(feed.SetupError, match="the accounts of this folder come from the fiche pond"):
        fiche.preview(other, tmp_path, ENV)
    monkeypatch.setenv("HUB_DATA", str(tmp_path))
    assert cli.main(["accounts"]) == 2
    assert "come from the fiche pond" in capsys.readouterr().err


@pytest.mark.parametrize(("refs", "why"), [(["sec:12"], "ten figures"),
                                           ([f"sec:{i:010d}" for i in range(101)], "more than 100")])
def test_a_fiche_with_wrong_companies_is_refused(refs, why):
    with pytest.raises(feed.SetupError, match=why):
        fiche.parse(f'fiche = 1\nname = "pond"\nusage = "company"\naccounts = {json.dumps(refs)}\n')

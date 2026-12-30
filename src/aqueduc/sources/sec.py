"""The figures US-listed companies file with the SEC, free to reuse (docs/sources.md).

A company is named by its CIK, ten figures: ``sec:0000000000``. One record a figure, a period and a value filed: a value
filed again unchanged is not repeated, a revised one is another record with its own date. Nothing is computed.
A report the SEC's collection of figures lacks is read itself.

The SEC asks a program to say whom to contact. ``AQUEDUC_SEC_CONTACT`` holds what its user chooses to send, to the SEC
alone; it is never written, and without it nothing is asked.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import urllib.parse
import xml.etree.ElementTree as ET

from ..feed import stamp
from ..raw import FetchError

NAME = "sec"
TOPIC = "entreprises/comptes"
USAGE = "open"
SOURCE = "U.S. Securities and Exchange Commission, EDGAR"
FAMILY = "company.accounts"
KEY = "AQUEDUC_SEC_CONTACT"
REF = re.compile(r"^sec:(\d{10})$")
CONTACT = re.compile(r"^[ -~]{3,200}$")  # one line of plain characters: it goes into a header
FILINGS = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
REPORT = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{document}_htm.xml"
DOCUMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\.htm$")
FORMS = ("10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F")
PAUSE = 0.2  # five requests a second at most; the SEC allows ten
YEARS = 5
MAX_REPORTS = 8  # read one by one for a company in a run, the last ones first; each is some megabytes
# Each figure and the concepts it is filed under. The first that holds the period is taken, and the record names it.
FIGURES = {
    "revenue": ("Revenues", "RevenuesNetOfInterestExpense", "RegulatedAndUnregulatedOperatingRevenue",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "income_tax": ("IncomeTaxExpenseBenefit",),
    "net_income": ("NetIncomeLoss",),
    "eps_diluted": ("EarningsPerShareDiluted",),
    "dividend_per_share": ("CommonStockDividendsPerShareDeclared",),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capital_expenditure": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "assets": ("Assets",),
    "liabilities": ("Liabilities",),
    "equity": ("StockholdersEquity",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "long_term_debt": ("LongTermDebt",),
    "long_term_debt_current": ("LongTermDebtCurrent",),
    "long_term_debt_noncurrent": ("LongTermDebtNoncurrent",),
    "short_term_borrowings": ("ShortTermBorrowings",),
    "shares_outstanding": ("EntityCommonStockSharesOutstanding",),
}
KEPT = {c for concepts in FIGURES.values() for c in concepts}


def _is_ours(form: object) -> bool:
    return isinstance(form, str) and form.removesuffix("/A") in FORMS


def _clean_filings(body: bytes) -> bytes:
    """The reports with figures, the last one first: the rest (address, telephone, other filings) is not kept."""
    raw = json.loads(body)
    recent = raw["filings"]["recent"]
    columns = ("filingDate", "accessionNumber", "form", "reportDate", "primaryDocument", "isXBRL")
    reports = [dict(zip(("filed", "accn", "form", "period", "document"), row[:5], strict=True))
               for row in zip(*(recent[c] for c in columns), strict=True) if row[5] and _is_ours(row[2])]
    if not reports:
        raise FetchError("no annual or quarterly report with figures")
    reports.sort(key=lambda r: (r["filed"], r["accn"]), reverse=True)
    return json.dumps({"reports": reports, "listed": bool(raw["tickers"])}).encode()


def _clean_facts(body: bytes) -> bytes:
    """The concepts read here: a twentieth of the answer."""
    raw = json.loads(body)
    if "us-gaap" not in raw["facts"]:
        raise FetchError("no figures under the US accounting rules, the only ones read here")
    concepts = {c: v["units"] for rules in ("us-gaap", "dei") for c, v in raw["facts"].get(rules, {}).items()
                if c in KEPT}
    return json.dumps({"name": raw["entityName"], "concepts": concepts}).encode()


def _local(tag: str) -> tuple[str, str]:
    space, _, name = tag.rpartition("}")
    return space, name


def _measure(unit: ET.Element) -> str:
    """A unit as the SEC's collection writes it: USD, shares, USD/shares."""
    names = [(m.text or "").strip().rpartition(":")[2] for m in unit.iter() if _local(m.tag)[1] == "measure"]
    return "/".join(names)


def _precision(raw: str | None) -> float:
    try:
        return float(raw or "-inf")  # "INF" is an exact value
    except ValueError:
        return -math.inf


def _clean_report(body: bytes, cik: str) -> bytes:
    """The figures of one report, for the company as a whole: those of a branch, a segment or a subsidiary have a
    dimension, and are left out."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise FetchError("not a report as the SEC writes them")
    root = ET.fromstring(body)  # noqa: S314  no entity, checked above
    periods, units = {}, {}
    for e in root:
        name = _local(e.tag)[1]
        if name == "unit":
            units[e.get("id")] = _measure(e)
        elif name == "context":
            said = {_local(x.tag)[1]: (x.text or "").strip() for x in e.iter()}
            if not said.keys() & {"segment", "scenario"} and said.get("identifier", "").zfill(10) == cik:
                periods[e.get("id")] = (said.get("startDate"), said.get("instant") or said.get("endDate"))
    best: dict[tuple, tuple] = {}
    for e in root:
        space, name = _local(e.tag)
        if name not in KEPT or not re.search(r"/(us-gaap|dei)/", space) or e.get("contextRef") not in periods:
            continue
        text = (e.text or "").strip()
        if not text or e.get("unitRef") not in units:
            continue
        value = int(text) if re.fullmatch(r"-?\d+", text) else float(text)
        key = (name, units[e.get("unitRef")], *periods[e.get("contextRef")])
        precise = _precision(e.get("decimals"))
        if key not in best or precise > best[key][0]:  # one figure may be told twice, once rounded
            best[key] = (precise, value)
    return json.dumps([{"concept": c, "unit": u, "start": start, "end": end, "val": value}
                       for (c, u, start, end), (_, value) in best.items()]).encode()


def _since(now: dt.datetime) -> str:
    return (now - dt.timedelta(days=366 * YEARS)).date().isoformat()


class Reader:
    """The SEC for one run: once one of its hosts refuses, that host is asked nothing more."""

    def __init__(self, env) -> None:
        self._contact = (env.get(KEY) or "").strip()
        self._stopped: dict[str, FetchError] = {}

    def get(self, web, url: str, clean) -> tuple:
        if web.needs_key and not CONTACT.match(self._contact):
            raise FetchError(f"{KEY} is not set, or is not one line of plain characters (docs/sources.md)")
        host = urllib.parse.urlsplit(url).hostname or ""
        if host in self._stopped:
            raise self._stopped[host]
        try:
            body, known = web.get(url, pause=PAUSE, clean=clean, contact=self._contact)
        except FetchError as e:
            if e.stop:
                self._stopped[host] = e
            raise
        return json.loads(body), known


class Company:
    """One company, read as a list is (lists.py): whole, and only when it filed something new.

    ``notes``: what the reader of its figures should know. ``whole``: none of its reports has to be asked
    for again.
    """

    TOPIC, USAGE, SOURCE = TOPIC, USAGE, SOURCE

    def __init__(self, ref: str, reader: Reader) -> None:
        self.NAME, self._cik, self._reader = ref, REF.match(ref)[1], reader
        self.notes: list[str] = []
        self.whole = True
        self._reports: list[dict] = []

    def edition(self, web, now: dt.datetime) -> str:
        said, _ = self._reader.get(web, FILINGS.format(cik=self._cik), _clean_filings)
        self._reports = said["reports"]
        if not said["listed"]:
            self.notes.append("no title listed under this number: another company may have taken its place")
        return f"{self._reports[0]['filed']} {self._reports[0]['accn']}"

    def _read_missing(self, web, concepts: dict, now: dt.datetime) -> None:
        """Adds the figures of the reports the SEC's collection lacks, read in the reports themselves."""
        have = {f["accn"] for units in concepts.values() for facts in units.values() for f in facts}
        missing = [r for r in self._reports if r["accn"] not in have and r["filed"] >= _since(now)]
        for r in missing[:MAX_REPORTS]:
            what = f"the report filed on {r['filed']} (period to {r['period']}, {r['form']})"
            try:
                name = DOCUMENT.match(r["document"])
                if not name:
                    raise FetchError("its document has a name of another kind")
                url = REPORT.format(cik=int(self._cik), folder=r["accn"].replace("-", ""), document=name[1])
                facts, _ = self._reader.get(web, url, lambda body: _clean_report(body, self._cik))
            except (FetchError, ET.ParseError, ValueError) as e:
                why = str(e) if isinstance(e, FetchError) else type(e).__name__
                self.whole = False
                self.notes.append(f"{what} is not in the SEC's collection of figures, nor could it be read: {why}")
                continue
            for f in facts:
                concepts.setdefault(f["concept"], {}).setdefault(f["unit"], []).append(
                    {**f, "accn": r["accn"], "form": r["form"], "filed": r["filed"]})
            self.notes.append(f"{what} is not in the SEC's collection of figures: " + (
                "read in the report itself" if facts else "it holds none for this company"))
        if older := missing[MAX_REPORTS:]:
            self.notes.append(f"{len(older)} older reports are not in the SEC's collection of figures: not read")

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        raw, known = self._reader.get(web, FACTS.format(cik=self._cik), _clean_facts)
        concepts = raw["concepts"]
        self._read_missing(web, concepts, now)
        out = []
        for figure, names in FIGURES.items():
            taken: set[tuple] = set()
            for concept in names:
                mine = self._periods(concepts.get(concept, {}), now)
                for period, facts in mine.items():
                    if period not in taken:
                        out += self._records(figure, concept, period, facts, raw["name"], known)
                taken |= set(mine)
        return out

    @staticmethod
    def _periods(units: dict, now: dt.datetime) -> dict[tuple, list[dict]]:
        """The values of a concept by unit and period, in the order they were filed."""
        out: dict[tuple, list[dict]] = {}
        for unit, facts in units.items():
            for f in facts:
                if f["end"] and _is_ours(f["form"]) and _since(now) <= f["end"] <= f["filed"] <= now.date().isoformat():
                    out.setdefault((unit, f.get("start"), f["end"]), []).append(f)
        return {period: sorted(facts, key=lambda f: (f["filed"], f["accn"])) for period, facts in out.items()}

    def _records(self, figure: str, concept: str, period: tuple, facts: list[dict], name: str,
                 known: dt.datetime) -> list[dict]:
        unit, start, end = period
        days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1 if start else None
        out, former = [], None
        for f in facts:
            value = f["val"]
            if type(value) not in (int, float) or not math.isfinite(value) or value == former:
                continue
            former = value
            out.append({
                "record_id": f"{self.NAME}/{figure}/{unit}/{start or ''}_{end}@{f['accn']}", "entity_id": self.NAME,
                "source_family": FAMILY, "event_time": f"{end}T00:00:00Z", "available_time": stamp(known),
                "source": SOURCE, "usage": USAGE, "ref": self.NAME, "name": name, "figure": figure, "value": value,
                "unit": unit, "period_start": start, "period_end": end, "days": days, "filed": f["filed"],
                "form": f["form"], "filing": f["accn"], "concept": concept})
        return out

    def still(self, record: dict, now: dt.datetime) -> bool:
        return record["period_end"] >= _since(now)

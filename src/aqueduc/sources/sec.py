"""The figures US-listed companies file with the SEC, free to reuse (docs/sources.md).

A company is named by its CIK, ten figures: ``sec:0000000000``. One record a figure, a period and a value filed: a value
filed again unchanged is not repeated, a revised one is another record with its own date. Nothing is computed.

The SEC asks a program to say whom to contact. ``AQUEDUC_SEC_CONTACT`` holds what its user chooses to send, to the SEC
alone; it is never written, and without it nothing is asked.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re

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
FORMS = ("10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F")
PAUSE = 0.2  # five requests a second at most; the SEC allows ten
YEARS = 5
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
    """The last filing with figures: the rest of the answer (address, telephone, other filings) is not kept."""
    raw = json.loads(body)
    recent = raw["filings"]["recent"]
    rows = zip(recent["filingDate"], recent["accessionNumber"], recent["form"], recent["isXBRL"], strict=True)
    last = max(((day, number) for day, number, form, figures in rows if figures and _is_ours(form)), default=None)
    if last is None:
        raise FetchError("no annual or quarterly report with figures")
    return json.dumps({"filed": last[0], "filing": last[1], "listed": bool(raw["tickers"])}).encode()


def _clean_facts(body: bytes) -> bytes:
    """The concepts read here: a twentieth of the answer."""
    raw = json.loads(body)
    if "us-gaap" not in raw["facts"]:
        raise FetchError("no figures under the US accounting rules, the only ones read here")
    concepts = {c: v["units"] for rules in ("us-gaap", "dei") for c, v in raw["facts"].get(rules, {}).items()
                if c in KEPT}
    return json.dumps({"name": raw["entityName"], "concepts": concepts}).encode()


def _since(now: dt.datetime) -> str:
    return (now - dt.timedelta(days=366 * YEARS)).date().isoformat()


class Reader:
    """The SEC for one run: once it refuses, it is asked nothing more."""

    def __init__(self, env) -> None:
        self._contact = (env.get(KEY) or "").strip()
        self._stopped: FetchError | None = None

    def get(self, web, url: str, clean) -> tuple[dict, dt.datetime]:
        if web.needs_key and not CONTACT.match(self._contact):
            raise FetchError(f"{KEY} is not set, or is not one line of plain characters (docs/sources.md)")
        if self._stopped:
            raise self._stopped
        try:
            body, known = web.get(url, pause=PAUSE, clean=clean, contact=self._contact)
        except FetchError as e:
            self._stopped = e if e.stop else None
            raise
        return json.loads(body), known


class Company:
    """One company, read as a list is (lists.py): whole, and only when it filed something new.

    ``notes``: what the reader of its figures should know. ``whole``: its last report is among them.
    """

    TOPIC, USAGE, SOURCE = TOPIC, USAGE, SOURCE

    def __init__(self, ref: str, reader: Reader) -> None:
        self.NAME, self._cik, self._reader = ref, REF.match(ref)[1], reader
        self.notes: list[str] = []
        self.whole = True

    def edition(self, web, now: dt.datetime) -> str:
        last, _ = self._reader.get(web, FILINGS.format(cik=self._cik), _clean_filings)
        if not last["listed"]:
            self.notes.append("no title listed under this number: another company may have taken its place")
        return f"{last['filed']} {last['filing']}"

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        raw, known = self._reader.get(web, FACTS.format(cik=self._cik), _clean_facts)
        concepts = raw["concepts"]
        filed, filing = last.split(" ")
        self.whole = any(f["accn"] == filing for units in concepts.values() for facts in units.values() for f in facts)
        if not self.whole:
            self.notes.append(f"the SEC does not give the figures of the report filed on {filed} (yet)")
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
                if _is_ours(f["form"]) and _since(now) <= f["end"] <= f["filed"] <= now.date().isoformat():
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

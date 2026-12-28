"""ADEME's lists of the cars sold in France: the yearly ones, 2001 to 2015, and today's (docs/sources.md)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import urllib.parse
import zipfile

from .. import xls
from ..feed import stamp
from ..raw import FetchError
from .base import instant_of
from .sheets import Reader, Want, fold, number, sheet, value

SOURCE = "ADEME, Car Labelling"
LICENCE = "Licence Ouverte"
SET = "https://www.data.gouv.fr/api/1/datasets/53ba4c07a3a729219b7bead3/"
PAGE = "https://www.data.gouv.fr/datasets/53ba4c07a3a729219b7bead3"
FILES = "https://static.data.gouv.fr/resources/"
MAX_BYTES = 64 * 1024 * 1024
NOW_SET = "https://data.ademe.fr/data-fair/api/v1/datasets/ademe-car-labelling"
NOW_PAGE = "https://data.ademe.fr/datasets/ademe-car-labelling"

# What each column is called through the years, folded. The first that is there counts.
COLUMNS = {
    "make": ("marque", "marques", "libmrq", "libmrqdoss"),
    "variant": ("modeleversion", "modelesversions", "dscom", "designationcommerciale", "modele"),
    "energy": ("energie", "carburant", "carb", "typcbr", "codcbr", "energ"),
    "power": ("puissancereelle", "puissancemax", "puiss", "puissmax", "puissancemaximalekw"),
    "gearbox": ("bv", "typboitenbrapp", "boitedevitesse"),
    "consumption_urban": ("urb", "urbain", "consourb", "consourb93", "consommationurbainel100km"),
    "consumption_road": ("exurb", "consoexurb", "consommationextraurbainel100km"),
    "consumption_mixed": ("mixte", "consomixte", "consommationmixtel100km"),
    "co2": ("co2", "co2gkm", "co2mixte"),
    "mass_running": ("masseordmamin", "massevideeurominkg"),
    "mass_running_most": ("masseordmamax", "massevideeuromaxkg")}
# The list of 2006 has no line of titles; its columns are those of 2003.
UNTITLED = ["marque", "modeleversion", "cnit", "mine", "energie", "fiscale", "puissancereelle", "bv", "urb", "exurb",
            "mixte", "co2"]
ENERGY = {"ES": "petrol", "GO": "diesel", "EL": "electric", "GN": "natural gas", "GP": "lpg", "FE": "ethanol"}
GEARBOX = {"M": "manual", "A": "automatic", "V": "continuous"}
RUNNING = "in running order: with its fluids and a driver of 75 kg"
CYCLE = "former European cycle (NEDC)"


def _clean(body: bytes) -> bytes:
    """The files' titles, addresses and dates: the rest of the page's description is not kept."""
    return json.dumps([{k: r.get(k) for k in ("title", "url", "last_modified")}
                       for r in json.loads(body)["resources"]]).encode()


def _tables(raw: bytes) -> list[list[list]]:
    """The one file of the archive: a former Excel workbook, or lines cut by semicolons."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info, = (i for i in z.infolist() if not i.is_dir())
        if info.file_size > MAX_BYTES:
            raise FetchError("a list larger than expected")
        body = z.read(info)
    if body.startswith(xls.MAGIC):
        return xls.read(body)
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("cp1252", "replace")
    return [list(csv.reader(io.StringIO(text), delimiter=";"))]


def _lines(table: list[list]):
    """Each line as a dictionary of the columns known here."""
    if not table:
        return
    titles = [fold(str(c)) for c in table[0]]
    if not set(titles) & set(COLUMNS["make"]):
        titles, table = UNTITLED, [[], *table]
    where = {}
    for name, known in COLUMNS.items():
        if found := next((t for t in known if t in titles), None):
            where[name] = titles.index(found)
    if not {"make", "variant", "power"} <= set(where):
        raise FetchError("the list's columns have other names")
    for cells in table[1:]:
        yield {name: str(cells[i]).strip() if i < len(cells) else "" for name, i in where.items()}


def _energy(code: str) -> str | None:
    """« ES/GP » is petrol and lpg; a code not known here is left as it is."""
    parts = [ENERGY.get(p, p) for p in re.split(r"[/+]", code.upper()) if p]
    return "+".join(parts) or None


def _values(line: dict) -> list[dict]:
    kind, _, gears = line.get("gearbox", "").partition(" ")
    least, most = number(line.get("mass_running")), number(line.get("mass_running_most"))
    return [v for v in (
        value("energy", _energy(line.get("energy", ""))),
        value("power", number(line.get("power"))),
        value("gearbox", GEARBOX.get(kind)),
        value("gears", number(gears)),
        *(value(k, number(line.get(k)), note=CYCLE) for k in COLUMNS if k.startswith("consumption")),
        value("co2", number(line.get("co2")), note=CYCLE),
        value("mass_running", least, note=RUNNING),
        value("mass_running", most if most != least else None, note=RUNNING)) if v]


class Yearly:
    """One car in the list of its year."""

    NAME, KINDS, SOURCE, USAGE = "carlab", ("car",), SOURCE, "open"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return 2001 <= self._want.year <= 2015

    def _file(self, web) -> dict:
        body, _ = self._reader.get(web, SET, clean=_clean)
        mine = [r for r in json.loads(body) if str(r["title"]).startswith(f"[{self._want.year}]")
                and str(r["url"]).startswith(FILES) and str(r["url"]).endswith(".zip")]
        if not mine:
            raise FetchError(f"no list of {self._want.year} that can be read here")
        return mine[0]

    def edition(self, web, now: dt.datetime) -> str:
        return f"{self._want.year} {stamp(instant_of(self._file(web)['last_modified']))}"

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        url = self._file(web)["url"]
        body, known = self._reader.get(web, url)
        lines = self._reader.once(url, lambda: [x for t in _tables(body) for x in _lines(t)])
        found: dict[tuple, list[dict]] = {}
        for line in lines:
            if fold(line["make"]) == fold(self._want.make) and self._want.names(line["variant"]):
                key = (line["variant"], line.get("gearbox", ""), line.get("energy", ""))
                found.setdefault(key, []).append(line)
        year = self._want.year
        return [r for key, same in sorted(found.items()) if (r := sheet(
            self._want, self.NAME, source=SOURCE, licence=LICENCE, url=PAGE, make=same[0]["make"],
            variant=" ".join(key[0].split()), key="/".join(key), event=last.split(" ")[1], known=known,
            years=(year, year), values=[v for line in same for v in _values(line)]))]


class Today:
    """One car in the list of those sold now."""

    NAME, KINDS, SOURCE, USAGE = "carlab-now", ("car",), SOURCE, "open"
    COLUMNS = ("Marque", "Description_Commerciale", "Energie", "Cylindrée", "Puissance_maximale", "Poids_à_vide",
               "Type_de_boite", "Nombre_rapports", "Conso_vitesse_mixte_Min", "Conso_vitesse_mixte_Max",
               "CO2_vitesse_mixte_Min", "CO2_vitesse_mixte_Max", "Masse_OM_Min", "Masse_OM_Max")
    ENERGY = {"ESSENCE": "petrol", "GAZOLE": "diesel", "ELECTRIC": "electric", "SUPERETHANOL": "ethanol",
              "ESS+G.P.L.": "petrol+lpg", "ESS+ELEC HNR": "petrol+electric", "GAZ+ELEC HNR": "diesel+electric",
              "ELEC+ESSENC HR": "petrol+electric, plug-in", "ELEC+GAZOLE HR": "diesel+electric, plug-in"}
    GEARBOX = {"MECANIQUE": "manual", "AUTOMATIQUE": "automatic", "VARIATION CONTINUE": "continuous",
               "VARIATION ELECTRIQUE": "continuous"}
    HYBRID = "of the combustion engine alone"
    CYCLE = "world cycle (WLTP)"

    def __init__(self, want: Want, reader: Reader) -> None:
        self._want, self._reader = want, reader

    def covers(self, now: dt.datetime) -> bool:
        return now.year - 1 <= self._want.year <= now.year

    def edition(self, web, now: dt.datetime) -> str:
        return stamp(instant_of(json.loads(self._reader.get(web, NOW_SET)[0])["dataUpdatedAt"]))

    def collect(self, web, now: dt.datetime, last: str) -> list[dict]:
        make = self._want.make.replace("-", " ").upper()
        url = f"{NOW_SET}/lines?" + urllib.parse.urlencode(
            {"size": 10000, "select": ",".join(self.COLUMNS), "qs": f'Marque:"{make}"'})
        body, known = self._reader.get(web, url)
        found: dict[str, list[dict]] = {}
        for line in json.loads(body)["results"]:
            if self._want.names(line["Description_Commerciale"]):
                found.setdefault(line["Description_Commerciale"], []).append(line)
        return [r for name, same in sorted(found.items()) if (r := sheet(
            self._want, self.NAME, source=SOURCE, licence=LICENCE, url=NOW_PAGE, make=same[0]["Marque"], variant=name,
            key=name, event=last, known=known, years=(int(last[:4]), int(last[:4])),
            values=[v for line in same for v in self._values(line)]))]

    def _values(self, line: dict) -> list[dict]:
        def two(name: str, column: str, note: str) -> list[dict | None]:
            least, most = number(line.get(f"{column}_Min")), number(line.get(f"{column}_Max"))
            return [value(name, least, note=note), value(name, most if most != least else None, note=note)]

        energy = str(line.get("Energie") or "")
        return [v for v in (
            value("energy", self.ENERGY.get(energy, energy.lower()) or None),
            value("displacement", number(line.get("Cylindrée"))),
            value("power", number(line.get("Puissance_maximale")),
                  note=self.HYBRID if "+" in energy and "ELEC" in energy else ""),
            value("mass_empty", number(line.get("Poids_à_vide"))),
            value("gearbox", self.GEARBOX.get(str(line.get("Type_de_boite")))),
            value("gears", number(line.get("Nombre_rapports"))),
            *two("consumption_mixed", "Conso_vitesse_mixte", self.CYCLE), *two("co2", "CO2_vitesse_mixte", self.CYCLE),
            *two("mass_running", "Masse_OM", RUNNING)) if v]

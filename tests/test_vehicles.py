"""The vehicles' sheets, on invented lists: no test reaches the network."""

import datetime as dt
import io
import json
import struct
import urllib.parse
import zipfile

import pytest

from aqueduc import cli, feed, fiche, raw, vehicles, xls, xlsx
from aqueduc.sources import astra, carlab, faa, rdw
from aqueduc.sources.sheets import Want, number, sheet, value, want

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
MONTH = dt.timedelta(days=31)
FEED = "etl/shared/{}/vehicules/fiches.json"
HERON, WREN = "car:pond/heron/2012", "motorcycle:pond/wren125s/2003"
CSV = ("lib_mrq;dscom;typ_cbr;puiss_max;typ_boite_nb_rapp;conso_urb_93;conso_exurb;conso_mixte;co2_mixte;"
       "masse_ordma_min;masse_ordma_max\n"
       "POND;HERON II 5P 2.0 (130ch);GO;96;M 6;8,1;4,8;6,0;159;1500;1520\n"
       "POND;HERON II 5P 2.0 (130ch);GO;96;M 6;8,1;4,8;5,900000191;157;1500;1520\n"
       "POND;HERON SW GPL;ES/GP;75;A 5;;;0;x;;\n"
       "POND;HERONRY;ES;60;M 5;5;4;4,5;100;900;900\n"
       "LAKE;HERON;ES;60;M 5;5;4;4,5;100;900;900\n")


def book(sheets):
    """A former Excel workbook, as small as one can be: texts in the shared table, numbers in the three ways."""
    def rec(kind, body):
        return struct.pack("<HH", kind, len(body)) + body

    texts = list(dict.fromkeys(c for s in sheets for r in s for c in r if isinstance(c, str)))
    records = [struct.pack("<II", len(texts), len(texts))]
    for t in texts:
        wide = any(ord(c) > 255 for c in t)
        said = t.encode("utf-16-le" if wide else "latin-1")
        room = 8000 - len(records[-1]) - 3
        if room < 2:
            records.append(b"")
            room = len(said)
        room -= room % 2
        records[-1] += struct.pack("<HB", len(t), int(wide)) + said[:room]
        if said[room:]:  # a text cut in two says again how it is written
            records.append(bytes([wide]) + said[room:])
    out = rec(xls.BOF, struct.pack("<HHIII", 0x0600, xls.BOOK, 0, 0, 0))
    out += b"".join(rec(xls.CONTINUE if i else xls.SST, r) for i, r in enumerate(records))
    out += rec(xls.EOF, b"")
    for s in sheets:
        out += rec(xls.BOF, struct.pack("<HHIII", 0x0600, 0x0010, 0, 0, 0))
        for y, row in enumerate(s):
            for x, cell in enumerate(row):
                if isinstance(cell, str):
                    out += rec(xls.LABEL_SST, struct.pack("<HHHI", y, x, 0, texts.index(cell)))
                elif cell == int(cell):
                    out += rec(xls.RK, struct.pack("<HHHI", y, x, 0, (int(cell) << 2) | 2))
                else:
                    out += rec(xls.NUMBER, struct.pack("<HHHd", y, x, 0, cell))
        out += rec(xls.EOF, b"")
    out = out.ljust(max(4096, -(-len(out) // 512) * 512), b"\0")  # a shorter stream would be kept elsewhere
    count = len(out) // 512
    chain = [xls.END + 1, xls.END + 2] + [i + 3 for i in range(count - 1)] + [0xFFFFFFFE]
    assert len(chain) <= 128
    chain += [0xFFFFFFFF] * (128 - len(chain))
    head = (xls.MAGIC + bytes(16) + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)).ljust(44, b"\0")
    head += struct.pack("<8I", 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    head += struct.pack("<109I", 0, *[0xFFFFFFFF] * 108)

    def entry(name, kind, start, size, child=0xFFFFFFFF):
        n = (name + "\0").encode("utf-16-le")
        return (n.ljust(64, b"\0") + struct.pack("<HBBIII", len(n), kind, 1, 0xFFFFFFFF, 0xFFFFFFFF, child)
                + bytes(36) + struct.pack("<IQ", start, size))

    folder = entry("Root Entry", 5, 0xFFFFFFFE, 0, 1) + entry("Workbook", 2, 2, len(out)) + bytes(256)
    return head + struct.pack("<128I", *chain) + folder + out


def workbook(rows, changed="2026-10-01T00:00:00Z", extra=""):
    """An Excel workbook: its first line in the shared texts, the others written in place, an empty cell left out."""
    def cell(y, x, c):
        at = f"{chr(65 + x // 26 - 1) if x > 25 else ''}{chr(65 + x % 26)}{y + 1}"
        if not y:
            return f'<c r="{at}" t="s"><v>{x}</v></c>'
        return f'<c r="{at}"><v>{c}</v></c>' if isinstance(c, (int, float)) else (
            f'<c r="{at}" t="inlineStr"><is><t>{c}</t></is></c>')

    ns = xlsx.NS.strip("{}")
    lines = "".join(f"<row>{''.join(cell(y, x, c) for x, c in enumerate(r) if c != '')}</row>"
                    for y, r in enumerate(rows))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">' + "".join(
            f"<si><r><t>{t[:2]}</t></r><r><t>{t[2:]}</t></r></si>" for t in rows[0]) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml",
                   f'{extra}<worksheet xmlns="{ns}"><sheetData>{lines}</sheetData></worksheet>')
        z.writestr("docProps/core.xml", f'<a xmlns:d="http://purl.org/dc/terms/"><d:modified>{changed}</d:modified></a>')
    return out.getvalue()


def zipped(body, name="list.csv"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, body)
    return out.getvalue()


def bike(name="WREN 125 S", n=10, **more):
    return {"handelsbenaming": name, "massa_ledig_voertuig": "106", "massa_rijklaar": "113", "wielbasis": "131",
            "vermogen_massarijklaar": "0.09", "cilinderinhoud": "124", "lengte": "0", "n": str(n), **more}


class Web:
    """The hosts, on invented answers."""

    def __init__(self):
        self.files = {2012: zipped(CSV.encode("cp1252"))}
        self.modified = "2014-07-07T08:00:00+00:00"
        self.bikes = {0: [bike()]}
        self.now = [{"Marque": "POND", "Description_Commerciale": "HERON 1.5 Hybrid", "Energie": "ESS+ELEC HNR",
                     "Cylindrée": 1498, "Puissance_maximale": 80, "Poids_à_vide": 1300, "Type_de_boite": "AUTOMATIQUE",
                     "Nombre_rapports": 0, "Conso_vitesse_mixte_Min": 4.5, "Conso_vitesse_mixte_Max": 5,
                     "CO2_vitesse_mixte_Min": 100, "CO2_vitesse_mixte_Max": 100, "Masse_OM_Min": 1400}]
        titles = ["ICAO_Code", "Manufacturer", "Model_FAA", "Physical_Class_Engine", *(c[0] for c in faa.COLUMNS)]
        self.planes = workbook([titles, *([line.get(t, "") for t in titles] for line in (
            {"ICAO_Code": "P172", "Manufacturer": "POND WORKS", "Model_FAA": "Pond Teal 172/Cut", "Num_Engines": 1,
             "Physical_Class_Engine": "Piston", "Wingspan_ft_without_winglets_sharklets": 36.1, "MTOW_lb": 2550,
             "MALW_lb": "N/A", "Approach_Speed_knot": 62},
            {"ICAO_Code": "P173", "Manufacturer": "POND WORKS", "Model_FAA": "Pond Teal 1720", "Length_ft": 30},
            {"ICAO_Code": "L172", "Manufacturer": "LAKE", "Model_FAA": "Lake 172", "Length_ft": 30}))])
        self.down, self.asked = {}, []

    def __call__(self, url, contact="", sift=None):
        if "wikipedia" in url:  # tests/test_wikipedia.py
            return b"{}"
        if "astra" in url:  # tests/test_astra.py
            return sift(io.BytesIO(";".join(astra.NEEDED).encode()))
        self.asked.append(url)
        for part, error in self.down.items():
            if part in url:
                raise error
        if url == faa.URL:
            return self.planes
        if url == carlab.SET:
            return json.dumps({"owner": "left out", "resources": [
                {"title": f"[{y}] list", "url": f"{carlab.FILES}{y}.zip", "last_modified": self.modified}
                for y in self.files]}).encode()
        if url.startswith(carlab.FILES):
            return self.files[int(url[-8:-4])]
        if url == carlab.NOW_SET:
            return json.dumps({"dataUpdatedAt": "2026-12-01T00:00:00Z"}).encode()
        if url.startswith(carlab.NOW_SET):
            return json.dumps({"results": self.now}).encode()
        assert "opendata.rdw.nl" in url
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["$query"][0]
        assert "kenteken" not in query and "count(*)" in query  # never one vehicle's line, never its plate
        around = {s: a for a in rdw.AROUND for s in [f"between {2003 - a}0101 and {2003 + a}1231"]}
        return json.dumps(next((self.bikes.get(a, []) for s, a in around.items() if s in query), [])).encode()


def live(root, web, now=NOW):
    return raw.Live(root, now, get=web, clock=lambda: now, sleep=lambda s: None)


def go(root, web, *refs, now=NOW, apps=False):
    said = vehicles.run(root, live(root, web, now), now, extra=refs, apps=apps)
    return said, json.loads((root / FEED.format("open")).read_text(encoding="utf-8"))["records"]


def of(record, name):
    return [v["value"] for v in record["values"] if v["name"] == name]


def test_a_sheet_says_its_source_its_licence_its_year_and_each_value(tmp_path):
    said, got = go(tmp_path, Web(), HERON)
    assert [r["variant"] for r in got] == ["HERON II 5P 2.0 (130ch)", "HERON SW GPL"]
    first = got[0]
    assert {k: v for k, v in first.items() if k != "values"} == {
        "record_id": f"{HERON}:carlab/heronii5p20130chm6go@2014-07-07T08:00:00Z", "entity_id": f"{HERON}:carlab",
        "source_family": "vehicle.sheet", "event_time": "2014-07-07T08:00:00Z",
        "available_time": "2026-12-05T06:00:00Z", "source": carlab.SOURCE, "usage": "open", "ref": HERON,
        "licence": "Licence Ouverte", "url": carlab.PAGE, "kind": "car", "make": "POND", "model": "heron",
        "year": 2012, "variant": "HERON II 5P 2.0 (130ch)", "year_from": 2012, "year_to": 2012}
    assert {"name": "power", "value": 96, "unit": "kW", "status": "published"} in first["values"]
    assert of(first, "energy") == ["diesel"] and of(first, "gears") == [6]
    assert of(got[1], "energy") == ["petrol+lpg"] and of(got[1], "gearbox") == ["automatic"]
    assert not vehicles.failed(said) and said["unknown"] == []
    assert json.loads((tmp_path / FEED.format("personal")).read_text(encoding="utf-8"))["records"] == []


def test_values_that_differ_both_stay_and_a_missing_one_is_left_out(tmp_path):
    _, (first, gpl) = go(tmp_path, Web(), HERON)
    assert of(first, "consumption_mixed") == [6, 5.9] and of(first, "co2") == [159, 157]
    assert of(first, "mass_running") == [1500, 1520]
    assert {v["name"] for v in gpl["values"]} == {"energy", "power", "gearbox", "gears"}


def test_a_power_narrows_the_variants(tmp_path):
    _, got = go(tmp_path, Web(), f"{HERON}/96kW")
    assert [r["variant"] for r in got] == ["HERON II 5P 2.0 (130ch)"]


@pytest.mark.parametrize("titles", [True, False])
def test_a_former_workbook_is_read_with_or_without_titles(tmp_path, titles):
    web, head = Web(), ["Marque", "Modèle Version", "CNIT", "Mine", "Énergie", "Fiscale", "Puissance réelle", "BV",
                        "Urb", "Ex-Urb", "Mixte", "CO2"]
    row = ["POND", "HERON 1.6", "X1", "", "ES", 6, 77, "M 5", 9.5, 5.5, 7, 165]
    web.files = {2006: zipped(book([[*([head] if titles else []), row], []]), "list.xls")}
    _, (got,) = go(tmp_path, web, "car:pond/heron/2006")
    assert (of(got, "power"), of(got, "consumption_urban"), of(got, "co2")) == ([77], [9.5], [165])


def test_a_workbook_keeps_its_texts_and_numbers():
    rows = [["é", "Ω long", 3, -2.5], ["", "é", 1e8, ""]]
    assert xls.read(book([rows])) == [rows]
    many = [[f"text number {i}"] for i in range(900)]
    assert xls.read(book([many])) == [many]  # the table of texts goes on over several records


@pytest.mark.parametrize("raw_", [b"", b"PK\3\4", xls.MAGIC + bytes(600), book([[["a"]]])[:1500]])
def test_a_broken_workbook_is_a_value_error(raw_):
    with pytest.raises(ValueError):
        xls.read(raw_)


def test_todays_list_gives_the_least_and_the_most(tmp_path):
    _, got = go(tmp_path, Web(), "car:pond/heron/2026")
    (one,) = got
    assert of(one, "consumption_mixed") == [4.5, 5] and of(one, "co2") == [100] and of(one, "mass_empty") == [1300]
    assert of(one, "energy") == ["petrol+electric"] and of(one, "gears") == []
    assert next(v for v in one["values"] if v["name"] == "power")["note"] == "of the combustion engine alone"


def test_the_register_counts_the_vehicles_that_give_a_value(tmp_path):
    web = Web()
    web.bikes[0] = [bike(n=60), bike("WREN125S", 30, massa_ledig_voertuig="110"), bike(n=2, wielbasis="999"),
                    bike("WREN 125 SPECIAL"), bike("WREN 125 S 25KW", 3)]
    _, (got,) = go(tmp_path, web, WREN)
    assert got["variant"] == "WREN 125 S" and (got["year_from"], got["year_to"]) == (2003, 2003)
    assert [(v["value"], v["count"]) for v in got["values"] if v["name"] == "mass_empty"] == [(106, 62), (110, 30)]
    assert of(got, "wheelbase") == [1.31] and of(got, "length") == []
    power, = [v for v in got["values"] if v["name"] == "power"]
    assert (power["value"], power["status"]) == (10.2, "computed")


def test_a_rare_model_is_looked_for_in_the_years_around(tmp_path):
    web = Web()
    web.bikes = {0: [bike(n=1)], 1: [bike(n=2)], 3: [bike(n=5)], 5: [bike(n=9)]}
    _, (got,) = go(tmp_path, web, WREN)
    assert (got["year_from"], got["year_to"]) == (2000, 2006) and got["values"][0]["count"] == 5


def test_the_registers_power_of_a_car_is_not_given_but_narrows(tmp_path):
    web = Web()
    web.bikes[0] = [bike("HERON", 6, massa_rijklaar="1500", vermogen_massarijklaar="0.06"),
                    bike("HERON", 6, massa_rijklaar="1501", vermogen_massarijklaar="0.12")]
    _, (got,) = go(tmp_path, web, "car:pond/heron/2003/96kW")
    assert of(got, "mass_ready") == [1500] and of(got, "power") == []


def test_the_engines_of_a_car_are_told_apart(tmp_path):
    web = Web()
    web.bikes[0] = [bike("HERON", 6, cilinderinhoud="1999"), bike("HERON", 6, cilinderinhoud="1596")]
    _, got = go(tmp_path, web, "car:pond/heron/2003")
    assert [r["variant"] for r in got] == ["HERON 1596 cm3", "HERON 1999 cm3"]


@pytest.mark.parametrize("model", ["172", "teal-172", "p172"])
def test_a_plane_is_found_by_its_name_or_its_code(tmp_path, model):
    said, (got,) = go(tmp_path, Web(), f"plane:pond/{model}/1975")
    assert (got["variant"], got["year_from"], got["event_time"]) == ("Pond Teal 172/Cut", None, "2026-10-01T00:00:00Z")
    assert {v["name"]: v["value"] for v in got["values"]} == {
        "engine": "piston", "engines": 1, "wingspan": 11, "mass_most": 1157, "approach_speed": 115}
    assert not vehicles.failed(said)


@pytest.mark.parametrize(("book_", "why"), [
    (b"no", "workbook"), (workbook([["ICAO_Code", "Other"], ["P172", "x"]]), "other names"),
    (workbook([["ICAO_Code"]], extra="<!DOCTYPE a>"), "workbook"), (zipped(b"x"), "workbook")])
def test_a_list_of_planes_that_cannot_be_read_is_a_fault(tmp_path, book_, why):
    web = Web()
    web.planes = book_
    said, got = go(tmp_path, web, "plane:pond/172/1975")
    assert why in said["vehicles"]["plane:pond/172/1975"]["faa"]["fault"] and got == []


def test_a_workbook_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(xlsx, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="larger"):
        xlsx.read(workbook([["a"]]))


def test_too_many_lines_are_a_fault(tmp_path, monkeypatch):
    monkeypatch.setattr(rdw, "ROWS", 1)
    said, _ = go(tmp_path, Web(), WREN)
    assert "more closely" in said["vehicles"][WREN]["rdw"]["fault"] and vehicles.failed(said)


def test_nothing_is_downloaded_again_until_the_source_changes(tmp_path):
    web = Web()
    _, first = go(tmp_path, web, HERON, WREN, "car:pond/ghost/2012")
    web.asked.clear()
    said, again = go(tmp_path, web, HERON, WREN, "car:pond/ghost/2012", now=NOW + dt.timedelta(days=1))
    assert web.asked == [carlab.SET] and again == first
    assert said["unknown"] == ["car:pond/ghost/2012"] and not vehicles.failed(said)
    web.asked.clear()
    go(tmp_path, web, WREN, now=NOW + MONTH)
    assert len(web.asked) == 1


def test_a_source_that_fails_leaves_the_others_and_its_former_values(tmp_path):
    web = Web()
    go(tmp_path, web, HERON, WREN)
    web.modified = "2026-12-05T08:00:00+00:00"
    web.down = {carlab.FILES: raw.FetchError("down", stop=True)}
    said, got = go(tmp_path, web, HERON, WREN, now=NOW + dt.timedelta(days=1))
    assert "fault" in said["vehicles"][HERON]["carlab"] and vehicles.failed(said)
    assert {r["ref"] for r in got} == {HERON, WREN}


def test_a_list_that_changed_its_columns_or_grew_too_much_is_a_fault(tmp_path, monkeypatch):
    web = Web()
    web.files[2012] = zipped(b"marque;autre\nPOND;1\n")
    said, _ = go(tmp_path, web, HERON)
    assert "other names" in said["vehicles"][HERON]["carlab"]["fault"]
    monkeypatch.setattr(carlab, "MAX_BYTES", 3)
    said, _ = go(tmp_path, web, HERON)
    assert "larger" in said["vehicles"][HERON]["carlab"]["fault"]
    said, _ = go(tmp_path, web, "car:pond/heron/2002")
    assert "no list of 2002" in said["vehicles"]["car:pond/heron/2002"]["carlab"]["fault"]


def test_the_apps_ask_and_a_wrong_reference_is_said(tmp_path):
    path = tmp_path / "pond/shared/wants/vehicules/fiches.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"v": 1, "topic": vehicles.TOPIC, "refs": [WREN, "car:pond/heron"]}), encoding="utf-8")
    refs, faults = feed.read_wants(tmp_path, vehicles.TOPIC)
    assert WREN in refs and not faults
    said, got = go(tmp_path, Web(), apps=True)
    assert {r["ref"] for r in got} == {WREN} and "is not a vehicle" in said["faults"]["car:pond/heron"]


@pytest.mark.parametrize(("text", "good"), [
    ("SV 650-S 25KW", True), ("POND SV650S", True), ("SV 650", False), ("SV 650 SX", False), ("1475", False)])
def test_a_model_is_the_first_words_of_a_name(text, good):
    assert Want("", "motorcycle", "pond", "sv650s", 2003).names(text) is good


def test_references_numbers_and_names_are_checked():
    assert want("boat:pond/skiff/1990").kind == "boat" and want("car:pond/heron/2007/96kW").power == 96
    assert want("car:Pond/heron/2007") is None and want("submarine:pond/heron/2007") is None
    assert [number(x) for x in ("1,5", "0", "-2", "nan", "x", None, "5,800000191")] == [
        1.5, None, None, None, None, None, 5.8]
    with pytest.raises(KeyError):
        value("licence_plate", "X")
    assert sheet(Want("", "car", "a", "b", 2000), "x", source="", licence="", url="", make="", variant="", key="",
                 event="", known=NOW, years=(None, None), values=[]) is None


def test_a_former_run_is_read_again_from_the_command_line(tmp_path, monkeypatch, capsys):
    web, former = Web(), raw.Live
    monkeypatch.setattr(cli, "Live", lambda root, now: former(root, now, get=web, sleep=lambda s: None))
    monkeypatch.setenv(feed.ENV, str(tmp_path))
    path = tmp_path / "pond/shared/wants/vehicules/fiches.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"v": 1, "topic": vehicles.TOPIC, "refs": [HERON]}), encoding="utf-8")
    assert cli.main(["vehicles"]) == 0
    run = json.loads(capsys.readouterr().out)["run"]
    assert cli.main(["replay", run]) == 0
    said = json.loads(capsys.readouterr().out)
    assert len(said["records"][f"{HERON}:carlab"]) == 2 and not said["faults"]


def test_a_fiche_names_its_vehicles(tmp_path):
    text = f'fiche = 1\nname = "pond"\nusage = "company"\nvehicles = ["{HERON}"]\n'
    f = fiche.parse(text)
    assert f.vehicles == (HERON,)
    seen = fiche.preview(f, tmp_path, {})
    assert seen["vehicles"] == [HERON] and any("vehicules" in w for w in seen["writes"])
    said, good = fiche.run(f, tmp_path, lambda at: live(tmp_path, Web(), at), NOW, {})
    assert good and said["vehicles"]["wanted"] == 1 and fiche.held_by(tmp_path, "vehicles") == "pond"
    with pytest.raises(feed.SetupError, match="not a vehicle"):
        fiche.parse(text.replace("heron/", "heron"))

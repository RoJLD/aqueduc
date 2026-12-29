"""What is read of Wikipedia's pages, on invented ones: no test reaches the network."""

import datetime as dt
import json

import pytest

from aqueduc import raw, vehicles, wikitext
from aqueduc.sources import wikipedia
from aqueduc.sources.sheets import Want
from aqueduc.sources.wikipedia import by_year, measures, periods

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
WREN = "motorcycle:pond/wren125s/2003"
BOX = """Prose {{other|x}}
{{Infobox motorcycle
| name = Pond Wren125 <!-- | torque = 99 Nm -->
| production = 1999–2012, 2016–present
| wheelbase = {{ubl
  | {{cvt|1440|mm|in|1}} (naked)<ref name="a">{{cite|title=9 mm}}</ref>
  | {{cvt|1430|mm|in|1}} (S)
  }}
| transmission = 6-speed [[Manual transmission|manual]], [[chain]]
| length =
| engine = 1.0 L [[a|b]]
| brakes = Front: disc<br />Rear: drum
}}
More prose, {{convert|1|mm}}.
"""
TABLE = """{| class="wikitable" style="x"
|+ Specifications
! Model year
! 1999–2002
! 2003
! 2004–06
|-
! Power
| {{Convert|10|hp|abbr=on}} @ 9000&nbsp;rpm
| colspan="2" | {{Convert|12|kW|abbr=on}} @ 8,800&nbsp;rpm (rear wheel)<ref name="b" />
|-
! Torque
| colspan="3" | {{Convert|10|lbfft|abbr=on}} @ 7000 rpm (claimed)
|-
!Dry weight
| 90 kg
| 100&nbsp;kg (220 lbs){{Verify source|date=May 2015}} 104&nbsp;kg (229 lbs) (S)

107&nbsp;kg (SA)
| 91 kg || extra
|-
! Fuel capacity
| colspan="3" | {{convert|11|L}}{{convert|10|L}} (California)
|-
! Front tire
| colspan="3" | 100/80-17 (52S), tubeless
|-
! Primary reduction
| colspan="3" | 34/71 (2.088)
|-
! 1st gear
| colspan="3" | 32/13 (2.461)
|-
! 2nd gear
| colspan="3" | 32/18 (1.777)
|-
! Final reduction
| colspan="3" | 45/15 (3.000)  46/15 on later models
|-
! Colours
| colspan="3" | red
|}
"""


def page(title="Pond Wren125", text=BOX + TABLE, **more):
    return {"title": title, "revisions": [{"revid": 7, "timestamp": "2026-12-01T10:00:00Z",
                                           "slots": {"main": {"content": text}}}], **more}


def go(root, *pages, ref=WREN):
    asked = []

    def get(url, contact=""):
        asked.append(url)
        return json.dumps({"query": {"pages": list(pages)}} if pages else {"batchcomplete": True}).encode()

    web = raw.Live(root, NOW, get=get, clock=lambda: NOW, sleep=lambda s: None)
    said = vehicles.run(root, web, NOW, extra=[ref], apps=False, sources=(wikipedia.Pages,))
    got = json.loads((root / "etl/shared/open/vehicules/fiches.json").read_text(encoding="utf-8"))["records"]
    return said, got, asked


def named(record):
    out = {}
    for v in record["values"]:
        out.setdefault(v["name"], []).append((v["value"], v.get("note", "")))
    return out


def test_the_infobox_and_the_column_of_the_year_are_read(tmp_path):
    said, (box, table), asked = go(tmp_path, page())
    assert named(box) == {
        "wheelbase": [(1.44, "naked"), (1.43, "S")], "transmission": [("6-speed manual, chain", "")],
        "brakes": [("Front: disc; Rear: drum", "")]}
    assert (box["variant"], box["year_from"], box["year_to"]) == ("Pond Wren125", 1999, 2012)
    assert (table["variant"], table["year_from"], table["year_to"]) == ("Pond Wren125, 2003", 2003, 2003)
    assert named(table) == {
        "power": [(12, "rear wheel")], "power_speed": [(8800, "rear wheel")],
        "torque": [(13.6, "claimed; converted from lbfft")], "torque_speed": [(7000, "claimed")],
        "mass_dry": [(100, "to be checked, says the page"), (104, "S"), (107, "SA")],
        "tank": [(11, ""), (10, "California")], "tyre_front": [("100/80-17 (52S), tubeless", "")],
        "primary_ratio": [(2.088, "")], "ratios": [([2.461, 1.777], "")], "gears": [(2, "")],
        "final_ratio": [(3, "46/15 on later models")]}
    assert table["licence"] == "CC BY-SA 4.0" and table["url"].endswith("?oldid=7")
    assert table["event_time"] == "2026-12-01T10:00:00Z"
    assert len(asked) == 1 and "gsrsearch=pond+wren125s" in asked[0]
    assert not vehicles.failed(said)


def test_an_error_said_with_a_good_status_is_a_fault(tmp_path):
    web = raw.Live(tmp_path, NOW, get=lambda url: b'{"error": {"code": "maxlag"}}', sleep=lambda s: None)
    said = vehicles.run(tmp_path, web, NOW, extra=[WREN], apps=False, sources=(wikipedia.Pages,))
    assert said["vehicles"][WREN]["wikipedia"]["fault"] == "Wikipedia answers maxlag" and vehicles.failed(said)


def test_a_page_of_other_years_or_of_another_model_is_left_out(tmp_path):
    old = BOX.replace("1999–2012, 2016–present", "1970–1980")
    said, got, _ = go(tmp_path, page(text=old), page("Pond Wren"), page("Lake Wren125"), page("Pond"),
                      page("Pond Wren125 Cross"))
    assert got == [] and said["unknown"] == [WREN] and not vehicles.failed(said)
    assert go(tmp_path)[1] == []


@pytest.mark.parametrize(("make", "model", "title", "good"), [
    ("pond", "wren125s", "Pond Wren125", True), ("pond", "heron", "Pond Heron (third generation)", True),
    ("pond", "c3aircross", "Pond C3", False), ("pond", "a45", "Pond A4", False),
    ("ilca", "teal", "Teal (dinghy)", True),
    ("lake", "teal", "Teal (dinghy)", False), ("pond", "heron", "Heron", False)])
def test_which_page_is_on_a_model(make, model, title, good):
    source = wikipedia.Pages(Want("", "car", make, model, 2003), None)
    assert source._is(title, {"name": "[[ILCA]]"}) is good


def test_years_measures_and_tables():
    assert periods("1999–02, 2016–present, 2020") == [(1999, 2002), (2016, None), (2020, 2020)]
    assert periods("1 November 2000 – 1 August 2007") == [(2000, 2007)]
    assert periods("November 1992 – 31 August 1996 (Europe); May 3, 1998 – present") == [(1992, 1996), (1998, None)]
    assert periods("1912 – 31, 2003 – 1990, 1956–2009, 1992–31") == [
        (1912, 1931), (2003, 2003), (1956, 2009), (1992, 1992)]
    units = wikipedia.LENGTH
    assert [v["value"] for v in measures("length", units, wikitext.plain("{{cvt|5|ft|6|in}}"))] == [1.676]
    assert [v["value"] for v in measures("length", units, wikitext.plain("{{cvt|4|-|5|m|ft}}, 13 ft"))] == [4, 5]
    assert [v["value"] for v in measures("mainsail_area", wikipedia.AREA, "7.06 m2 (76.0 sq ft)")] == [7.06]
    assert measures("length", units, "long, 12 bananas, 0 m") == []
    assert by_year([["Rig", "Area"], ["A", "7"]], 2003) is None and by_year([], 2003) is None
    assert by_year([["Year", "1999", "2001"], ["Power", "1 kW", "2 kW"]], 2003) is None


def test_markup_that_is_cut_or_nested_is_no_fault():
    assert wikitext.infobox("no box") == {}
    wikitext.infobox("{{Infobox x | a = 1 | b")
    assert wikitext.plain("[[File:x|a|b]] {{a|{{b}}}} '''c''' [https://pond.example d] {{cvt|3}}") == "c d"
    assert wikitext.tables('{| a\n| rowspan="2" | x\n|}') == []
    assert wikitext.tables("{|\n! a !! b\n|-\n| c || style=\"x\" | d\n|}") == [[["a", "b"], ["c", "d"]]]

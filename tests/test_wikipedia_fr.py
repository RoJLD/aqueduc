"""What is read of Wikipedia's French pages on motorcycles, on invented ones: no test reaches the network."""

import datetime as dt
import json

import pytest

from aqueduc import raw, vehicles
from aqueduc.sources import wikipedia, wikipedia_fr
from aqueduc.sources.wikipedia_fr import _figure

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
BOX = """{{Infobox Motocyclette |
 Nom = Pond W125 |
 Années de production = 1998 - 2004 |
 Cylindrée = {{unité|124|cm³}} (56,5 x {{unité|49.5|mm}}) |
 Puissance = 13 |
 Régime Puissance = 9500 |
 Couple = 1,05 |
 Régime Couple = 8000 |
 Boîte de vitesses = 6 |
 Transmission = par [[chaîne]] |
 Vitesse maximale = |
 Frein avant = 1 disque ∅ {{unité|240|mm}} |
 Roue avant = 2,75 x 21 |
 Empattement = {{formatnum:1310}} |
 Poids à sec = 105 |
 Réservoir = 9L dont 1,5L de réserve |
}}"""


def page(title="Pond 125 Wren", text=BOX):
    return {"title": title, "revisions": [{"revid": 7, "timestamp": "2026-12-01T10:00:00Z",
                                           "slots": {"main": {"content": text}}}]}


def go(root, *pages, ref="motorcycle:pond/wren125/2003", sources=(wikipedia_fr.Pages,), refuse=False):
    asked, slept = [], []

    def get(url, contact=""):
        asked.append(url)
        if refuse:
            raise raw.FetchError("en.wikipedia.org: HTTP 429", stop=True)
        return json.dumps({"query": {"pages": list(pages)}}).encode()
    web = raw.Live(root, NOW, get=get, clock=lambda: NOW, sleep=slept.append)
    said = vehicles.run(root, web, NOW, extra=[ref], apps=False, sources=sources)
    got = json.loads((root / "etl/shared/open/vehicules/fiches.json").read_text(encoding="utf-8"))["records"]
    return said, got, asked, slept


def test_figures_without_a_unit_get_the_one_of_the_infobox(tmp_path):
    _, (got,), (url,), _ = go(tmp_path, page())
    assert url.startswith("https://fr.wikipedia.org/w/api.php?")
    assert {v["name"]: (v["value"], v["unit"], v.get("note", "")) for v in got["values"]} == {
        "power": (9.6, "kW", "converted from ch"), "power_speed": (9500, "rpm", ""),
        "torque": (10.3, "Nm", "converted from m·kg"), "torque_speed": (8000, "rpm", ""),
        "displacement": (124, "cm3", ""), "wheelbase": (1.31, "m", ""), "mass_dry": (105, "kg", ""),
        "tank": (9, "l", ""), "gears": (6, "", ""), "transmission": ("par chaîne", "", ""),
        "brake_front": ("1 disque ∅ 240 mm", "", ""), "tyre_front": ("2,75 x 21", "", "")}
    assert (got["year_from"], got["year_to"], got["licence"]) == (1998, 2004, "CC BY-SA 4.0")
    assert got["url"] == "https://fr.wikipedia.org/w/index.php?oldid=7" and got["source"] == "Wikipedia (fr)"


@pytest.mark.parametrize(("couple", "torque"), [("10,3", [10.3]), ("1,05", [10.3]), ("4", []), ("", [])])
def test_the_power_tells_the_unit_of_the_torque(tmp_path, couple, torque):
    _, (got,), *_ = go(tmp_path, page(text=BOX.replace("Couple = 1,05", f"Couple = {couple}")))
    assert [v["value"] for v in got["values"] if v["name"] == "torque"] == torque


@pytest.mark.parametrize(("ref", "title", "found"), [
    ("w125/2003", "Pond 125 Wren", 1), ("wren125/2003", "Pond Wren 125 Transit", 1), ("wren125/2003", "Pond Wren", 0),
    ("wren125/2003", "Pond Wren 125 X", 0), ("wren125/2003", "Lake Wren 125", 0), ("wren125/2010", "Pond Wren 125", 0)])
def test_which_page_is_on_the_model(tmp_path, ref, title, found):
    assert len(go(tmp_path, page(title), ref=f"motorcycle:pond/{ref}")[1]) == found


@pytest.mark.parametrize(("ref", "words"), [("wren125s", "wren+125+s"), ("wren-125", "wren+125"), ("wren", "wren")])
def test_letters_and_figures_are_searched_apart(tmp_path, ref, words):
    _, _, (url,), _ = go(tmp_path, ref=f"motorcycle:pond/{ref}/2003")
    assert f"gsrsearch=pond+{words}&" in url


@pytest.mark.parametrize("made", ["depuis 1998", "1998 à 2004", "1998-2004"])
def test_the_years_are_written_in_several_ways(tmp_path, made):
    assert len(go(tmp_path, page(text=BOX.replace("1998 - 2004", made)))[1]) == 1


def test_without_its_years_or_its_values_a_page_says_nothing(tmp_path):
    assert go(tmp_path, page(text=BOX.replace("1998 - 2004", "")))[1] == []
    bare = "{{Infobox Motocyclette|Nom=Pond W125|Années de production=2003}}"
    assert go(tmp_path / "b", page(text=bare))[1] == []


@pytest.mark.parametrize(("text", "got"), [
    ("1440", 1440), ("1 440 mm", 1440), ("1440mm", 1440), ("168 à 170", None), ("168-170", None), ("168/170", None),
    ("56 in", None), ("environ 1440", None), ("1440 (S)", 1440), ("17,5", 17.5), ("", None), ("168 ou 170", None)])
def test_a_figure_is_read_or_left_out(text, got):
    assert _figure(text, "mm") == got


def test_the_two_languages_are_asked_slowly_and_left_at_the_first_refusal(tmp_path):
    both = (wikipedia.Pages, wikipedia_fr.Pages)
    assert go(tmp_path, page(), sources=both)[3] == [5]
    said, _, asked, _ = go(tmp_path / "b", sources=both, refuse=True)
    assert len(asked) == 1 and vehicles.failed(said)

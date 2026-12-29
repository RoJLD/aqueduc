"""The Swiss type approvals, on invented lines: no test reaches the network."""

import csv
import datetime as dt
import io
import json

import pytest

from aqueduc import raw, vehicles
from aqueduc.sources import astra

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.UTC)
CAR = {"makeName": "POND", "commercialName": "Heron 2.0 TDCi", "type": "H4Y               moteur: ABCD  4 portes",
       "chTypeApprovalNumber": "1ZZ001", "dateOfApproval": "2005-10-13", "dateOfApprovalExpiry": "2010-12-31",
       "chFuelType": "D", "maximumNetPower": "96,00", "engineSpeedMaximumNetPower": "3500", "maximumTorque": "330,00",
       "engineSpeedMaximumTorque": "1800", "gearboxEmissions1.chGearboxType": "m6", "engineCapacity": "1998",
       "gearboxEmissions2.chGearboxType": "m7a", "gearboxEmissions3.chGearboxType": "s", "lengthMinimum": "4731",
       "lengthMaximum": "4756", "chMassOfTheVehicleInRunningOrderMinimum": "1493", "axleSpacingMinimum12": "2754",
       "mainBrakeType": "assist., hydr., circ.-X, \ndisques/disques, ABS", "secondaryBrakeType": "circuits du frein",
       "chTyreRims": "205/50R16 89W/90V;  6.5x16 / 225/40R18 89W/90V;  7.5x18", "placeOfManufacture": "Pond"}
BIKE = {"makeName": "LAKE-SHORE", "commercialName": "Wren M620 i.e.", "type": "M4", "chTypeApprovalNumber": "6ZZ001",
        "dateOfApproval": "2001-07-19", "maximumNetPower": "44,00", "maximumTorque": "53,00",
        "mainBrakeType": "hydr., 2 disques, percés, sur rAV", "secondaryBrakeType": "rAR= hydr., 1 disque, percé",
        "chTyreRims": "AV= 120/60ZR17 (55W);  MT3.50x17\nAR= 160/60ZR17 (69W);  4.50x17\nmin. index  AV= 61H / AR= 80H"}


def table(*lines, columns=(*astra.COLUMNS, "placeOfManufacture")):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, columns, delimiter=";", quoting=csv.QUOTE_ALL, extrasaction="ignore")
    w.writeheader()
    w.writerows(lines)
    return out.getvalue().encode("utf-8-sig")


def go(root, refs, *lines, body=None, get=None):
    asked = []

    def web(url, contact="", sift=None):
        asked.append(url)
        return sift(io.BytesIO(table(*lines) if body is None else body))
    now = raw.Live(root, NOW, get=get or web, clock=lambda: NOW, sleep=lambda s: None)
    said = vehicles.run(root, now, NOW, extra=refs, apps=False, sources=(astra.Approvals,))
    feed = json.loads((root / "etl/shared/open/vehicules/fiches.json").read_text(encoding="utf-8"))
    return said, feed["records"], asked


def of(record, name):
    return [v["value"] for v in record["values"] if v["name"] == name]


def test_a_car_gives_its_torque_tyres_and_brakes_with_its_approval(tmp_path):
    ref = "car:pond/heron/2007/96kW"
    others = ({**CAR, "maximumNetPower": "85,00"}, {**CAR, "dateOfApproval": "2008-01-01"},
              {**CAR, "dateOfApprovalExpiry": "2006-01-01"}, {**CAR, "commercialName": "Heronry"})
    said, (got,), _ = go(tmp_path, [ref], CAR, {**CAR, "chTypeApprovalNumber": "1ZZ002"}, *others)
    assert got["variant"] == "Heron 2.0 TDCi, type H4Y, 4 doors (approval 1ZZ001, 1ZZ002)"
    assert (got["year_from"], got["year_to"], got["event_time"]) == (2005, 2010, "2026-12-01T00:00:00Z")
    assert (of(got, "torque"), of(got, "torque_speed"), of(got, "power"), of(got, "energy")) == (
        [330], [1800], [96], ["diesel"])
    assert of(got, "tyres") == ["205/50R16 89W/90V", "225/40R18 89W/90V"]
    assert of(got, "brakes") == ["assist., hydr., circ.-X, disques/disques, ABS"]
    assert of(got, "gearbox") == ["manual", "automated manual", "continuous"] and of(got, "gears") == [6, 7]
    assert of(got, "length") == [4.731, 4.756] and of(got, "wheelbase") == [2.754]
    assert of(got, "mass_running") == [1493] and not vehicles.failed(said)


def test_a_motorcycles_wheels_are_told_apart_and_its_range_may_come_first(tmp_path):
    _, (got,), _ = go(tmp_path, ["motorcycle:lake-shore/m620/2003"], BIKE)
    assert of(got, "tyre_front") == ["120/60ZR17 (55W)"] and of(got, "tyre_rear") == ["160/60ZR17 (69W)"]
    assert of(got, "brake_front") == ["hydr., 2 disques, percés"]
    assert of(got, "brake_rear") == ["hydr., 1 disque, percé"]
    assert of(got, "tyres") == of(got, "brakes") == [] and got["year_to"] is None


def test_an_estate_and_its_tailgate_are_said(tmp_path):
    _, (got,), _ = go(tmp_path, ["car:pond/heron/2007"], {**CAR, "chNrOfDoors": "4+1", "chVehicleBodyFormCode": "161"})
    assert got["variant"] == "Heron 2.0 TDCi, type H4Y, estate, 5 doors (approval 1ZZ001)"


def test_the_initial_of_the_range_before_the_figure_is_not_part_of_the_name(tmp_path):
    assert go(tmp_path, ["motorcycle:lake-shore/wren620/2003"], {**BIKE, "commercialName": "Wren W620 i.e."})[1]


def test_the_brakes_of_both_wheels_in_one_text(tmp_path):
    odd = {**BIKE, "mainBrakeType": "hydr., 1 disque,\nsur rAV; ABS\nméc., tambour s. rAR\nhydr., disque sur rAV+rAR",
           "secondaryBrakeType": ""}
    _, (got,), _ = go(tmp_path, ["motorcycle:lake-shore/m620/2003"], odd)
    assert (of(got, "brake_front"), of(got, "brake_rear"), of(got, "brakes")) == (
        ["hydr., 1 disque; ABS"], ["méc., tambour"], ["hydr., disque sur rAV+rAR"])


def test_only_the_makes_wanted_are_kept_and_the_file_is_read_once(tmp_path):
    refs = ["car:pond/heron/2007", "car:lake/teal/2007"]
    lines = [CAR, {**CAR, "makeName": "LAKE", "commercialName": "Teal"}, {**CAR, "makeName": "MARSH"}]
    _, got, asked = go(tmp_path, refs, *lines)
    assert {r["make"] for r in got} == {"POND", "LAKE"} and asked == [astra.FILES["car"]]
    kept, = (tmp_path / "etl/raw").glob("*/0000.bin")
    text = kept.read_text(encoding="utf-8")
    assert "LAKE" in text and "MARSH" not in text and "placeOfManufacture" not in text
    assert json.loads((kept.parent / "index.json").read_text(encoding="utf-8"))["answers"][0]["cleaned"] is True
    again = vehicles.replay(raw.Replay(tmp_path, kept.parent.name), NOW, refs, sources=(astra.Approvals,))
    assert again["faults"] == {} and len(again["records"]) == 2


@pytest.mark.parametrize(("body", "why"), [
    (b"", "no column"), (table(CAR, columns=astra.COLUMNS[1:]), "no column chTypeApprovalNumber"),
    (table(CAR) + b"\xff\xff", "UnicodeDecodeError"), (table(CAR) + b'"' + b"x" * 200000, "Error")])
def test_a_file_that_is_not_as_it_was_is_a_fault(tmp_path, body, why):
    said, got, _ = go(tmp_path, ["car:pond/heron/2007"], body=body)
    assert why in json.dumps(said) and vehicles.failed(said) and got == []


def test_too_many_versions_ask_for_a_closer_name(tmp_path, monkeypatch):
    many = [{**CAR, "maximumNetPower": str(50 + n)} for n in range(astra.SHEETS + 1)]
    said, _, _ = go(tmp_path, ["car:pond/heron/2007"], *many)
    assert "more closely" in json.dumps(said)
    monkeypatch.setattr(astra, "MAX_BYTES", 10)
    assert "for these makes" in json.dumps(go(tmp_path / "b", ["car:pond/heron/2007"], CAR)[0])


class Answer(io.BytesIO):
    """What a host sends: it may stop before the end, or refuse to go on."""

    def __init__(self, body, whole, status=200, mark="a", breaks=False):
        super().__init__(body)
        self.headers, self.status = {"Content-Length": str(whole), "ETag": mark}, status
        self.breaks = breaks

    def read(self, *n):
        got = super().read(*n)
        if not got and self.breaks:
            raise ConnectionResetError
        return got


def large(monkeypatch, *answers):
    asked, left = [], list(answers)
    monkeypatch.setattr(raw.urllib.request, "urlopen", lambda req, timeout: asked.append(req) or left.pop(0))
    monkeypatch.setattr(raw.time, "sleep", lambda s: None)
    return raw.http_get("https://x.y/", sift=lambda r: r.read()), [r.get_header("Range") for r in asked]


def test_a_large_answer_that_stops_is_taken_up_where_it_was(monkeypatch):
    got = large(monkeypatch, Answer(b"one ", 13), Answer(b"two ", 9, 206, breaks=True), Answer(b"three", 5, 206))
    assert got == (b"one two three", [None, "bytes=4-", "bytes=8-"])


@pytest.mark.parametrize("answers", [
    [Answer(b"one", 9), Answer(b"other one", 9)],             # another file since
    [Answer(b"one", 9, mark="")],                             # nothing tells whether it is the same
    [Answer(b"one", 9)] + [Answer(b"", 6, 206) for _ in range(raw.TRIES)]])  # nothing comes any more
def test_a_large_answer_that_cannot_be_taken_up_is_a_fault(monkeypatch, answers):
    with pytest.raises(raw.FetchError):
        large(monkeypatch, *answers)


def test_before_1995_there_is_no_file():
    assert not astra.Approvals(vehicles.want("car:pond/heron/1994"), vehicles.Reader()).covers(NOW)

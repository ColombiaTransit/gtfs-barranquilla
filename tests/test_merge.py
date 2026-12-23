"""The merged feed: shared stops, clashes and calendars (scripts/merge_feeds.py)."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import merge_feeds


def feed(route, agency, stops, end):
    days = {"weekday": "1111100", "saturday": "0000010", "sunday": "0000001"}
    names = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    return {
        "agency": [{"agency_id": agency, "agency_name": agency}],
        "routes": [{"route_id": route, "agency_id": agency}],
        "stops": [{"stop_id": s, "stop_name": f"{agency} {s}", "stop_lat": lat, "stop_lon": "-74.8"} for s, lat in stops],
        "trips": [{"trip_id": f"{route}-weekday", "route_id": route, "service_id": "weekday", "shape_id": route}],
        "stop_times": [{"trip_id": f"{route}-weekday", "stop_id": s, "stop_sequence": str(i)} for i, (s, _) in enumerate(stops)],
        "shapes": [{"shape_id": route, "shape_pt_sequence": "1"}],
        "frequencies": [{"trip_id": f"{route}-weekday", "start_time": "05:00:00"}],
        "calendar": [{"service_id": s, "start_date": "20261221", "end_date": end, **dict(zip(names, v))} for s, v in days.items()],
        "calendar_dates": [{"service_id": "sunday", "date": "20261225", "exception_type": "1"}],
        "attributions": [{"attribution_id": "amb"}],
        "feed_info": [{"feed_start_date": "20261221", "feed_end_date": end}],
    }


@pytest.fixture
def feeds():
    transmetro = feed("r1", "transmetro", [("stop_1", "10.9"), ("stop_2", "10.95")], "20271221")
    urban = feed("A1", "coolitoral", [("stop_1", "10.9001"), ("SIU_9", "10.92")], "20270320")
    return transmetro, urban


def test_shared_stop_is_one_stop_with_the_data_of_transmetro(feeds):
    out, shared = merge_feeds.merge(*feeds)
    assert shared == {"stop_1"}
    assert [s["stop_id"] for s in out["stops"]] == ["stop_1", "stop_2", "SIU_9"]
    assert out["stops"][0]["stop_name"] == "transmetro stop_1"
    assert {r["trip_id"] for r in out["stop_times"] if r["stop_id"] == "stop_1"} == {"r1-weekday", "A1-weekday"}


def test_merged_feed_has_the_shortest_calendar(feeds):
    out, _ = merge_feeds.merge(*feeds)
    assert {c["end_date"] for c in out["calendar"]} == {"20270320"} == {out["feed_info"][0]["feed_end_date"]}


def test_a_code_that_moved_is_not_shared(feeds):
    transmetro, urban = feeds
    urban["stops"][0]["stop_lat"] = "10.91"
    out, shared = merge_feeds.merge(transmetro, urban)
    assert not shared
    assert "urbana_stop_1" in {s["stop_id"] for s in out["stops"]}


def test_a_stop_that_transmetro_no_longer_has_stays(feeds):
    transmetro, urban = feeds
    transmetro["stops"].pop(0)
    transmetro["stop_times"].pop(0)
    out, shared = merge_feeds.merge(transmetro, urban)
    assert not shared
    assert "stop_1" in {s["stop_id"] for s in out["stops"]}


def test_same_route_id_or_other_holidays_are_refused(feeds):
    transmetro, urban = feeds
    other = copy.deepcopy(urban)
    other["routes"][0]["route_id"] = "r1"
    with pytest.raises(ValueError, match="same ID"):
        merge_feeds.merge(transmetro, other)
    urban["calendar_dates"][0]["date"] = "20270111"
    with pytest.raises(ValueError, match="public holidays"):
        merge_feeds.merge(transmetro, urban)

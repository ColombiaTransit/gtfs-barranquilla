"""Merge the Transmetro feed and the city bus feed into one feed for the whole metropolitan area.

The city bus feed uses the stop IDs of Transmetro (stop_<code>) for stops that are the same. In the merged feed the
routes of both share those stops, with the name and place from the newest Transmetro data.

    python scripts/merge_feeds.py --start-date gtfs.zip       # start date to build the city bus feed for
    python scripts/merge_feeds.py gtfs.zip urbanas.zip output.zip
"""
import argparse
import csv
import io
import json
import math
import zipfile
from pathlib import Path

KEYS = {
    "agency": ("agency_id",), "routes": ("route_id",), "stops": ("stop_id",), "trips": ("trip_id",),
    "stop_times": ("trip_id", "stop_sequence"), "shapes": ("shape_id", "shape_pt_sequence"),
    "frequencies": ("trip_id", "start_time"),
}
SAME_STOP_METRES = 60
MIN_SHARED = 120
CONTACT = "https://github.com/ColombiaTransit/gtfs-barranquilla/issues"


def load(path):
    with zipfile.ZipFile(path) as z:
        return {
            n.removesuffix(".txt"): list(csv.DictReader(io.StringIO(z.read(n).decode("utf-8-sig"), newline="")))
            for n in z.namelist()
        }


def distance(a, b):
    lat, lon = float(a["stop_lat"]) - float(b["stop_lat"]), float(a["stop_lon"]) - float(b["stop_lon"])
    return math.hypot(lat * 110620, lon * 109345)


def shared_stops(transmetro, urban):
    """Give the shared IDs. A code that Transmetro moved to another place gets its own ID in the city bus feed."""
    known = {s["stop_id"]: s for s in transmetro["stops"]}
    shared, renamed = set(), {}
    for s in urban["stops"]:
        if s["stop_id"] in known:
            if distance(s, known[s["stop_id"]]) <= SAME_STOP_METRES:
                shared.add(s["stop_id"])
            else:
                renamed[s["stop_id"]] = f"urbana_{s['stop_id']}"
    return shared, renamed


def check_calendars(transmetro, urban):
    """Both feeds use the services weekday, saturday and sunday. The merged feed takes the calendar of the city buses."""
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    pattern = [{c["service_id"]: tuple(c[d] for d in days) for c in t["calendar"]} for t in (transmetro, urban)]
    if pattern[0] != pattern[1]:
        raise ValueError("The feeds have different service days")
    start, end = urban["calendar"][0]["start_date"], urban["calendar"][0]["end_date"]
    if any(not c["start_date"] <= start <= end <= c["end_date"] for c in transmetro["calendar"]):
        raise ValueError("The Transmetro feed does not cover the calendar of the city buses")
    holidays = [
        {d["date"] for d in t["calendar_dates"] if d["service_id"] == "sunday" and d["exception_type"] == "1" and start <= d["date"] <= end}
        for t in (transmetro, urban)
    ]
    if holidays[0] != holidays[1]:
        raise ValueError(f"The feeds have different public holidays: {sorted(holidays[0] ^ holidays[1])}")


def merge(transmetro, urban):
    check_calendars(transmetro, urban)
    shared, renamed = shared_stops(transmetro, urban)
    for row in urban["stops"] + urban["stop_times"]:
        row["stop_id"] = renamed.get(row["stop_id"], row["stop_id"])
    out = {
        "feed_info": [{**urban["feed_info"][0], "feed_contact_url": CONTACT}],
        "calendar": urban["calendar"], "calendar_dates": urban["calendar_dates"], "attributions": urban["attributions"],
    }
    for name, key in KEYS.items():
        first = {tuple(r[c] for c in key): r for r in transmetro[name]}
        extra = [r for r in urban[name] if name != "stops" or r["stop_id"] not in shared]
        clash = first.keys() & {tuple(r[c] for c in key) for r in extra}
        if clash:
            raise ValueError(f"The same ID in both feeds, in {name}: {sorted(clash)[:5]}")
        out[name] = transmetro[name] + extra
    used = {r["stop_id"] for r in out["stop_times"]}
    out["stops"] = [s for s in out["stops"] if s["stop_id"] in used]
    check_links(out)
    return out, shared


def check_links(t):
    ids = {n: {r[c] for r in t[n]} for n, c in (("agency", "agency_id"), ("routes", "route_id"), ("stops", "stop_id"),
                                               ("trips", "trip_id"), ("calendar", "service_id"), ("shapes", "shape_id"))}
    for r in t["routes"]:
        r["agency_id"] = r.get("agency_id") or "transmetro"
    links = [("routes", "agency_id", "agency"), ("trips", "route_id", "routes"), ("trips", "service_id", "calendar"),
             ("trips", "shape_id", "shapes"), ("stop_times", "trip_id", "trips"), ("stop_times", "stop_id", "stops"),
             ("frequencies", "trip_id", "trips")]
    for name, column, target in links:
        missing = {r[column] for r in t[name] if r[column]} - ids[target]
        if missing:
            raise ValueError(f"{name}.{column} not in {target}: {sorted(missing)[:5]}")


def write(tables, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, rows in sorted(tables.items()):
            f = io.StringIO(newline="")
            writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), restval="", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            z.writestr(f"{name}.txt", f.getvalue())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start-date", type=Path)
    parser.add_argument("feeds", type=Path, nargs="*")
    args = parser.parse_args()
    if args.start_date:
        day = load(args.start_date)["calendar"][0]["start_date"]
        print(f"{day[:4]}-{day[4:6]}-{day[6:]}")
        return
    if len(args.feeds) != 3:
        parser.error("Give the Transmetro feed, the city bus feed and the output file")
    tables, shared = merge(load(args.feeds[0]), load(args.feeds[1]))
    if len(shared) < MIN_SHARED:
        raise SystemExit(f"Only {len(shared)} shared stops; expected at least {MIN_SHARED}")
    write(tables, args.feeds[2])
    print(json.dumps({"shared_stops": len(shared), **{k: len(v) for k, v in tables.items()}}))


if __name__ == "__main__":
    main()

"""Shared helper for reading data/raw/{troncal,alimentadora}_routes.jsonl.

Every transform/*.py module that needs the scraped route records goes
through this, so "what counts as an active, usable route record" is
defined in exactly one place. It also completes records whose map lacks
something the feed needs: a stop code, the stop order, or all stops.
"""
from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

from .text_cleaning import clean_text_field

logger = logging.getLogger(__name__)

METRES_PER_DEGREE = (110_620, 109_345)  # latitude, longitude in Barranquilla
MAX_METRES_FROM_LINE = 150
SAME_PLACE_METRES = 80

# States that mean the bus does not stop there. All others seen so far mean
# that it does: ACTIVO, Existente, Nuevo, Punto de Transbordo.
_NOT_SERVED_RE = re.compile(r"omitid|inactiv|suspend|elimin|retirad", re.IGNORECASE)

# S40 has no map (Google answers 404), but its page lists the stations. It
# runs over the same busway as S1.
ROUTES_WITHOUT_MAP = {
    "s40": {"stops": ["206", "204", "203", "104", "102", "101", "100"], "line_of": "s1"},
}


def iter_routes(paths: list[Path], *, include_suspended: bool = False) -> Iterator[dict]:
    routes = []
    for path in paths:
        if not path.exists():
            logger.warning("route file not found, skipping: %s", path)
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                route = json.loads(line)
                if route.get("error"):
                    logger.warning(
                        "skipping %s (%s) -- scrape failed: %s",
                        route.get("slug"), route.get("system"), route["error"],
                    )
                    continue
                if route.get("suspended") and not include_suspended:
                    continue
                routes.append(route)

    _complete_codes(routes)
    for route in routes:
        _complete_order(route)
    _complete_routes_without_map(routes)
    yield from routes


def route_id(route: dict) -> str:
    # the slug is unique and stable even for a route with no KML data yet
    # (e.g. a scrape failure); prefer it over anything KML-derived.
    return f"route_{route['system']}_{route['slug']}"


def is_served(stop: dict) -> bool:
    """A stop with a code where the bus stops. Some maps also hold points
    that are not stops at all, e.g. Google's own example places; those have
    no code."""
    return bool(clean_text_field(stop.get("cod_parada"))) and not _NOT_SERVED_RE.search(stop.get("estado") or "")


def sorted_active_stops(route: dict) -> list[dict]:
    """This route's stops, in travel order, excluding any the KML itself
    flagged as not served or with no usable sequence."""
    stops = [s for s in route.get("stops", []) if is_served(s) and s.get("secuencia") is not None]
    stops.sort(key=lambda s: s["secuencia"])
    # A1-2 has the same stop twice in a row
    return [s for i, s in enumerate(stops) if i == 0 or s["cod_parada"] != stops[i - 1]["cod_parada"]]


def metres(a: dict, b: dict) -> float:
    return math.hypot((a["lat"] - b["lat"]) * METRES_PER_DEGREE[0], (a["lon"] - b["lon"]) * METRES_PER_DEGREE[1])


def _complete_codes(routes: list[dict]) -> None:
    """New stops have the code "Nuevo". Use the code that another map gives
    for a stop with the same name and place, and else one made of the name."""
    known: dict[str, list[dict]] = {}
    for route in routes:
        for stop in route.get("stops", []):
            if (stop.get("cod_parada") or "").isdigit():
                known.setdefault(_slug(stop.get("nombre")), []).append(stop)
    for route in routes:
        for stop in route.get("stops", []):
            code = stop.get("cod_parada")
            if code and code.lower().startswith("nuev"):
                name = _slug(stop.get("nombre"))
                same = [s for s in known.get(name, []) if metres(s, stop) < SAME_PLACE_METRES]
                stop["cod_parada"] = same[0]["cod_parada"] if same else f"nuevo-{name}"


def _complete_order(route: dict) -> None:
    """If no stop of the map has a sequence (S1), order them along the line
    of the route. Stops far from the line belong to another route."""
    stops, line = route.get("stops") or [], route.get("shape_coordinates") or []
    if not stops or len(line) < 2 or any(s.get("secuencia") is not None for s in stops):
        return
    placed = []
    for stop in stops:
        away, along = _place_on_line(stop, line)
        if away <= MAX_METRES_FROM_LINE:
            placed.append((along, stop))
        else:
            logger.warning("%s: stop %s is %d m from the line, left out", route["slug"], stop.get("nombre"), away)
    for i, (_, stop) in enumerate(sorted(placed, key=lambda p: p[0]), 1):
        stop["secuencia"] = i


def _place_on_line(stop: dict, line: list[list[float]]) -> tuple[float, float]:
    """(distance to the line, distance along the line), in metres."""
    ky, kx = METRES_PER_DEGREE
    px, py = stop["lon"] * kx, stop["lat"] * ky
    best, done = (math.inf, 0.0), 0.0
    for (lon1, lat1), (lon2, lat2) in pairwise(line):
        ax, ay, dx, dy = lon1 * kx, lat1 * ky, (lon2 - lon1) * kx, (lat2 - lat1) * ky
        length = math.hypot(dx, dy)
        if length:
            t = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / length**2))
            best = min(best, (math.hypot(ax + t * dx - px, ay + t * dy - py), done + t * length))
        done += length
    return best


def _complete_routes_without_map(routes: list[dict]) -> None:
    by_slug = {r["slug"]: r for r in routes}
    stops = {s["cod_parada"]: s for r in routes for s in r.get("stops", []) if is_served(s)}
    for slug, spec in ROUTES_WITHOUT_MAP.items():
        route = by_slug.get(slug)
        if not route or sorted_active_stops(route) or not all(code in stops for code in spec["stops"]):
            continue
        route["stops"] = [{**stops[code], "secuencia": i, "estado": "ACTIVO"} for i, code in enumerate(spec["stops"], 1)]
        route["shape_coordinates"] = by_slug.get(spec["line_of"], {}).get("shape_coordinates") or []


def _slug(text: str | None) -> str:
    plain = unicodedata.normalize("NFKD", clean_text_field(text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")

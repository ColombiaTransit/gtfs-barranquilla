"""Route names and destinations for passengers.

A feeder route is one loop from a station through its neighbourhoods and
back. Its trips show the neighbourhood until the far end of the loop, and
the station after that. Trunk routes show their last station.
"""
from __future__ import annotations

import re

from ._routes_io import metres, sorted_active_stops
from .text_cleaning import clean_text_field

LOOP_METRES = 200  # first and last stop closer than this: the route is a loop
STATION_METRES = 450  # feeders that start in the street near a station

_CODE_RE = re.compile(r"^\s*([AU])-?(\d+(?:-\d+)?)\s+(.+)$", re.IGNORECASE)
_NOTE_RE = re.compile(r"\s*\(.*?\)|\s*/.*$")  # "(opera con desvío)", "/ fines de semana"
_ACCENTS = {"Joaquin": "Joaquín", "Ramaya": "Ramayá", "Galan": "Galán", "Atlantico": "Atlántico", "Chiquinquira": "Chiquinquirá"}

# Routes whose own name is not a destination: (outbound, back)
_DESTINATIONS = {
    "ruta-chevere": ("Ciénaga de Mallorquín", "Gran Malecón"),
    "a1-2-carrera-ocho": ("Carrera Ocho", "Calle 30"),  # starts far from a station
}

# Routes with a clear destination that is not the point farthest away
_TURNS_AT = {"a3-31-aeropuerto": "Aeropuerto Internacional"}


def split_name(route: dict) -> tuple[str, str]:
    """("A8-1", "Paraíso") for "A8-1 Paraíso". The second part is empty for
    trunk routes, whose page only gives the code."""
    text = clean_text_field(route.get("route_code"))
    m = _CODE_RE.match(text)
    if not m:
        return text, ""
    return f"{m[1].upper()}{m[2]}", _NOTE_RE.sub("", m[3]).strip()


def long_name(route: dict) -> str:
    stops = sorted_active_stops(route)
    name = split_name(route)[1]
    if not name and route["slug"] in _DESTINATIONS:
        return " - ".join(reversed(_DESTINATIONS[route["slug"]]))
    if name or not stops:
        return name
    return f"{clean_text_field(stops[0]['nombre'])} - {clean_text_field(stops[-1]['nombre'])}"


def stations(routes: list[dict]) -> list[dict]:
    return [s for r in routes for s in sorted_active_stops(r) if re.match(r"(Est\.|Portal) ", s.get("nombre") or "")]


def headsigns(route: dict, all_stations: list[dict]) -> list[str]:
    """The destination shown at each stop of the route."""
    stops = sorted_active_stops(route)
    first, last = stops[0], stops[-1]
    if metres(first, last) > LOOP_METRES:
        return [_station_name(last["nombre"])] * len(stops)

    near = min(all_stations, key=lambda s: metres(s, first), default=None)
    home = near if near and metres(near, first) <= STATION_METRES else last
    out, back = _DESTINATIONS.get(route["slug"], (split_name(route)[1], _station_name(home["nombre"])))
    turn = max(range(len(stops)), key=lambda i: metres(stops[i], first))
    if route["slug"] in _TURNS_AT:
        turn = next((i for i, s in enumerate(stops) if s["nombre"].startswith(_TURNS_AT[route["slug"]])), turn)
    return [out if i < turn else back for i in range(len(stops))]


def _station_name(name: str) -> str:
    name = re.sub(r"^Est\.\s*", "", clean_text_field(name))
    return " ".join(_ACCENTS.get(word, word) for word in name.split(" "))

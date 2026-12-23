"""Builds GTFS routes.txt from the scraped route records.

The names come from names.py: "A8-1" and "Paraíso" for a feeder, "R1" and
"Portal de Soledad - Est. Joe Arroyo" for a trunk route. The "Recorrido"
paragraph is a prose description and goes in route_desc.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ._routes_io import iter_routes, route_id
from .names import long_name, split_name
from .text_cleaning import clean_text_field

ROUTE_TYPE_BUS = 3


def build_routes(route_jsonl_paths: list[Path], *, include_suspended: bool = False) -> pd.DataFrame:
    rows = []
    for route in iter_routes(route_jsonl_paths, include_suspended=include_suspended):
        rows.append(
            {
                "route_id": route_id(route),
                "route_short_name": split_name(route)[0],
                "route_long_name": long_name(route),
                # scraped prose ("Recorrido") is the source of the
                # new_line_in_value / invalid_character errors a real
                # gtfs-validator run found -- see text_cleaning.py
                "route_desc": clean_text_field(route.get("recorrido_text")),
                "route_type": ROUTE_TYPE_BUS,
            }
        )

    if not rows:
        raise ValueError(
            "No routes found -- either `gtfsbaq fetch` hasn't run, or every "
            "route was suspended/failed to scrape."
        )
    return pd.DataFrame(rows).drop_duplicates(subset="route_id").reset_index(drop=True)

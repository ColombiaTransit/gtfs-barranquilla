"""Maps whose stop table has other columns, no order or no codes, and the destinations made from them."""
import json

import pytest

from gtfs_pipeline.sources.transmetro import parse_kml
from gtfs_pipeline.transform._routes_io import iter_routes, sorted_active_stops
from gtfs_pipeline.transform.names import headsigns, long_name, split_name, stations
from gtfs_pipeline.transform.trips_and_stop_times import build_trips_stop_times_frequencies


def kml(columns, rows, line=()):
    points = "".join(
        "<Placemark><ExtendedData>"
        + "".join(f'<Data name="{c}"><value>{v}</value></Data>' for c, v in zip(columns, row[:-1]))
        + f"</ExtendedData><Point><coordinates>{row[-1]},0</coordinates></Point></Placemark>"
        for row in rows
    )
    if line:
        points += f"<Placemark><LineString><coordinates>{' '.join(line)}</coordinates></LineString></Placemark>"
    return f'<kml xmlns="http://www.opengis.net/kml/2.2"><Document>{points}</Document></kml>'


def write(tmp_path, *routes):
    path = tmp_path / "routes.jsonl"
    base = {"suspended": False, "recorrido_text": "", "horario_lines": ["Lunes a viernes: de 5:00 a.m. a 6:00 p.m."]}
    path.write_text("\n".join(json.dumps({**base, **r}) for r in routes), encoding="utf-8")
    return [path]


@pytest.mark.parametrize("columns", [
    ("COD_PARADA", "NOMBRE_PAR", "SECUENCIA_", "ESTADO"),
    ("COD_PARADA", "NOMBRE_PARADA", "SECUENCIA_PARADA", "ESTADO"),
    ("Id Parada", "Parada", "Orden", "Observaci\ufffd"),
    ("COD", "NOMBRE DE", "SEC", "DETALLE"),
    ("COD PAR", "NOMBRE DE PARADA", "SEC", "DETALLE"),
    ("Codigo", "Nombre de", "Orden", "Detalle"),
])
def test_every_known_layout_gives_the_same_stop(columns):
    stop = parse_kml(kml(columns, [("206", "Est. Joe Arroyo", "1", "Existente", "-74.8,10.9")]))["stops"][0]
    assert (stop["cod_parada"], stop["nombre"], stop["secuencia"]) == ("206", "Est. Joe Arroyo", 1)


def test_stops_that_are_skipped_or_are_no_stop_are_left_out(tmp_path):
    rows = [("1", "A", "1", "ACTIVO", "-74.8,10.9"), ("2", "B", "2", "OMITIDO POR DESVIO", "-74.81,10.9"),
            ("3", "C", "3", "Punto de Transbordo", "-74.82,10.9"), ("", "La Torre Eiffel", "", "", "2.29,48.85")]
    data = parse_kml(kml(("COD", "NOMBRE DE", "SEC", "DETALLE"), rows))
    route, = iter_routes(write(tmp_path, {"system": "alimentadora", "slug": "x", "route_code": "A1-9 X", **data}))
    assert [s["cod_parada"] for s in sorted_active_stops(route)] == ["1", "3"]


def test_stops_without_order_follow_the_line_and_s40_uses_them(tmp_path):
    codes = ["206", "204", "203", "104", "102", "101", "100"]
    rows = [(c, f"Est. {c}", f"{-74.80 - i / 100},10.9") for i, c in enumerate(codes)]
    rows = rows[::-1] + [("201", "Est. Parque Cultural del Caribe", "-74.80,10.95")]
    data = parse_kml(kml(("CODIGO_PAR", "NOMBRE_PAR"), rows, line=("-74.80,10.9,0", "-74.86,10.9,0")))
    s1 = {"system": "troncal", "slug": "s1", "route_code": "S1", **data}
    s40 = {"system": "troncal", "slug": "s40", "route_code": "S40", "stops": [], "shape_coordinates": []}
    routes = list(iter_routes(write(tmp_path, s1, s40)))
    assert [[s["cod_parada"] for s in sorted_active_stops(r)] for r in routes] == [codes, codes]
    assert routes[1]["shape_coordinates"] == routes[0]["shape_coordinates"]


def test_new_stops_get_the_code_of_another_map_or_one_from_their_name(tmp_path):
    columns = ("Codigo", "Nombre de", "Orden")
    a = parse_kml(kml(columns, [("20834", "Calle 72 Lado Norte", "1", "-74.8,10.9")]))
    b = parse_kml(kml(columns, [("Nuevo", "Calle 72 Lado Norte", "1", "-74.8001,10.9"), ("Nuevo", "Parque Ñame", "2", "-74.9,10.9")]))
    routes = list(iter_routes(write(tmp_path, *({"system": "alimentadora", "slug": s, "route_code": s, **d} for s, d in (("a", a), ("b", b))))))
    assert [s["cod_parada"] for s in routes[1]["stops"]] == ["20834", "nuevo-parque-name"]


@pytest.mark.parametrize(("text", "expected"), [
    ("A8-1 Paraíso", ("A8-1", "Paraíso")), ("U-30 Universidades (opera con desvío)", ("U30", "Universidades")),
    ("A9-4 Carrera 46 / fines de semana", ("A9-4", "Carrera 46")), ("A3-41  Villa Karla", ("A3-41", "Villa Karla")),
    ("R1", ("R1", "")), ("Ruta Chévere", ("Ruta Chévere", "")),
])
def test_code_and_name_are_split(text, expected):
    assert split_name({"route_code": text}) == expected


def test_a_loop_shows_the_neighbourhood_and_then_the_station(tmp_path):
    rows = [("9", "Calle 45", "1", "-74.801,10.9"), ("1", "A", "2", "-74.81,10.9"), ("2", "B", "3", "-74.82,10.9"),
            ("3", "C", "4", "-74.81,10.901"), ("9", "Calle 45", "5", "-74.801,10.9")]
    loop = {"system": "alimentadora", "slug": "a1-3-galan", "route_code": "A1-3 Galán", **parse_kml(kml(("COD", "NOMBRE DE", "SEC"), rows))}
    trunk_rows = [("100", "Portal de Soledad", "1", "-74.9,10.9"), ("103", "Est. Joaquin Barrios Polo", "2", "-74.8,10.9")]
    trunk = {"system": "troncal", "slug": "r1", "route_code": "R1", **parse_kml(kml(("COD", "NOMBRE DE", "SEC"), trunk_rows))}
    paths = write(tmp_path, loop, trunk)
    routes = list(iter_routes(paths))
    assert headsigns(routes[0], stations(routes)) == ["Galán"] * 2 + ["Joaquín Barrios Polo"] * 3
    assert headsigns(routes[1], stations(routes)) == ["Joaquín Barrios Polo"] * 2
    assert [long_name(r) for r in routes] == ["Galán", "Portal de Soledad - Est. Joaquin Barrios Polo"]

    trips, stop_times, _ = build_trips_stop_times_frequencies(paths)
    assert list(trips["trip_headsign"]) == ["Galán", "Joaquín Barrios Polo"]
    assert (stop_times[stop_times["trip_id"].str.contains("r1")]["stop_headsign"] == "").all()

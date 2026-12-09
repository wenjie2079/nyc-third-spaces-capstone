"""Export a self-contained viewer for the school-to-candidate walking network."""

import argparse
import json
from pathlib import Path

import pandas as pd
from pyproj import Transformer
from shapely import transform

from plot_spatial_results import get_boundaries, polygons


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "outputs" / "advan_forecast" / "school_network"
PROJECT = Transformer.from_crs("EPSG:4326", "EPSG:26918", always_xy=True)


def map_data(directory, boundaries):
    schools = pd.read_csv(directory / "school_nodes_15min.csv", dtype={"school_id": str})
    places = pd.read_csv(directory / "candidate_nodes_15min.csv", dtype={"id_store": str})
    edges = pd.read_csv(directory / "school_poi_edges_15min.csv",
                        dtype={"school_id": str, "id_store": str})
    schools["x"], schools["y"] = PROJECT.transform(schools.lon.to_numpy(), schools.lat.to_numpy())
    places["x"], places["y"] = PROJECT.transform(places.lon.to_numpy(), places.lat.to_numpy())
    place_indices = pd.Series(range(len(places)), index=places.id_store)
    edges["destination"] = edges.id_store.map(place_indices)
    if edges.destination.isna().any() or not edges.school_id.isin(schools.school_id).all():
        raise ValueError("The edge list contains an unknown node")
    links = {
        school: [[int(i), round(minutes, 2)] for i, minutes in zip(group.destination, group.walk_min)]
        for school, group in edges.groupby("school_id", sort=False)
    }
    coast = {}
    for name, geometry in get_boundaries(boundaries).items():
        projected = transform(geometry, PROJECT.transform, interleaved=False).simplify(25)
        coast[name] = [
            [[[round(x), round(y)] for x, y in ring.coords] for ring in (part.exterior, *part.interiors)]
            for part in polygons(projected) if part.area >= 3000
        ]
    return {
        "coast": coast,
        "schools": [[row.school_id, row.school_name, row.borough, round(row.x), round(row.y),
                     row.routable, links.get(row.school_id, [])] for row in schools.itertuples()],
        "places": [[row.id_store, row.category, round(row.x), round(row.y)]
                   for row in places.itertuples()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", type=Path, default=RESULTS)
    parser.add_argument("--boundaries", type=Path, default=ROOT / "data/advan_forecast/nyc_boroughs.geojson")
    args = parser.parse_args()
    payload = json.dumps(map_data(args.network, args.boundaries), ensure_ascii=False,
                         separators=(",", ":")).replace("<", chr(92) + "u003c")
    template = Path(__file__).with_name("school_network_map.html").read_text(encoding="utf-8")
    output = args.network / "nyc_school_walk15_map.html"
    output.write_text(template.replace("/* NETWORK_DATA */", payload), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()

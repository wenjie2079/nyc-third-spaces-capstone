"""Export a self-contained viewer for the school-to-candidate walking network."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from pyproj import Transformer
from shapely import transform

from plot_spatial_results import get_boundaries, polygons
from school_access_metrics import DOE_FILE, enrollment_table


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "outputs" / "advan_forecast" / "school_network"
PROJECT = Transformer.from_crs("EPSG:4326", "EPSG:26918", always_xy=True)


def coast_data(boundaries):
    coast = {}
    for name, geometry in get_boundaries(boundaries).items():
        projected = transform(geometry, PROJECT.transform, interleaved=False).simplify(25)
        coast[name] = [
            [[[round(x), round(y)] for x, y in ring.coords] for ring in (part.exterior, *part.interiors)]
            for part in polygons(projected) if part.area >= 3000
        ]
    return coast


def map_data(directory, coast, register):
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
    if edges.duplicated(["school_id", "id_store"]).any() or not edges.walk_min.between(0, 15).all():
        raise ValueError("Duplicate school–candidate link or invalid walking time")
    if not schools.school_id.is_unique or not places.id_store.is_unique:
        raise ValueError("Duplicate school or candidate ID")
    if not set(schools.school_id).intersection(register):
        raise ValueError("Enrollment records did not match the network's school IDs")
    # Keep source precision for ordering, distance decay and category-specific metrics.
    links = {
        school: [[int(i), minutes] for i, minutes in zip(group.destination, group.walk_min)]
        for school, group in edges.groupby("school_id", sort=False)
    }
    return {
        "coast": coast,
        "schools": [[row.school_id, row.school_name, row.borough, round(row.x), round(row.y),
                     row.routable, links.get(row.school_id, []), row.building_code,
                     register.get(row.school_id, {}).get("enrollment")] for row in schools.itertuples()],
        "places": [[row.id_store, row.category, round(row.x), round(row.y)]
                   for row in places.itertuples()],
    }


def write_map(output, data, hosted_network=None):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", chr(92) + "u003c")
    template = Path(__file__).with_name("school_network_map.html").read_text(encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    names = Path(__file__).with_name("school_name_completions.json").read_text(encoding="utf-8")
    completions = json.dumps(json.loads(names), ensure_ascii=False).replace("<", chr(92) + "u003c")
    # Keep labels separate from the network so missing names never drop or merge destinations.
    labels = Path(__file__).with_name("poi_labels.json").read_text(encoding="utf-8")
    labels = json.dumps(json.loads(labels), ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    license_text = Path(__file__).with_name("CDLA-Permissive-2.0.txt").read_text(encoding="utf-8")
    html = (template.replace("/* SCHOOL_NAMES */", completions)
            .replace("/* POI_LABELS */", labels)
            .replace("/* HOSTED_NETWORK */ null", json.dumps(hosted_network))
            .replace("/* NETWORK_DATA */", payload))
    html += f"\n<!-- Overture Maps place names, October 2026\n{license_text}-->\n"
    output.write_text(html, encoding="utf-8")
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", type=Path, default=RESULTS)
    parser.add_argument("--enrollment", type=Path,
                        default=ROOT / "data/advan_forecast/school_network" / DOE_FILE,
                        help="NYCPS Demographic Snapshot or the 2025–26 school enrollment CSV")
    parser.add_argument("--boundaries", type=Path, default=ROOT / "data/advan_forecast/nyc_boroughs.geojson")
    parser.add_argument("--publish-network", action="store_true",
                        help="Export the authorized network data and viewer to the Pages directory")
    args = parser.parse_args()
    coast = coast_data(args.boundaries)
    network = map_data(args.network, coast, enrollment_table(args.enrollment))
    write_map(args.network / "nyc_school_walk15_map.html", network)
    if args.publish_network:
        docs = ROOT / "docs"
        docs.mkdir(exist_ok=True)
        payload = json.dumps(network, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        (docs / "network.json").write_bytes(payload)
        version = hashlib.sha256(payload).hexdigest()[:12]
        write_map(docs / "index.html", {"coast": coast, "schools": [], "places": []},
                  hosted_network=f"./network.json?v={version}")


if __name__ == "__main__":
    main()

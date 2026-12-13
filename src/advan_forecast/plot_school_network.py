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


def map_data(directory, coast, register=None, school_names=None):
    combined = register is None
    school_file, place_file, link_file = (
        ("schools.csv", "pois.csv", "links.csv") if combined else
        ("school_nodes_15min.csv", "candidate_nodes_15min.csv", "school_poi_edges_15min.csv")
    )
    schools = pd.read_csv(directory / school_file, dtype={"school_id": str})
    places = pd.read_csv(directory / place_file, dtype={"id_store": str})
    edges = pd.read_csv(directory / link_file, dtype={"school_id": str, "id_store": str})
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
    if not schools.routable.isin([True, False]).all() or edges.school_id.isin(
            schools.loc[~schools.routable, "school_id"]).any():
        raise ValueError("Invalid school route flag or links for an unmatched school")
    aliases = {}
    if combined:
        if (not schools.school_id.str.fullmatch(r"\d{12}").all() or
                not schools.sector.isin(["Public", "Private"]).all() or
                not schools.enrollment_k12.gt(0).all()):
            raise ValueError("Expected BEDS IDs, school sectors and positive K–12 enrollment")
        if school_names:
            directory_names = pd.read_csv(school_names, dtype=str)
            public = schools.loc[schools.sector.eq("Public"), "school_id"]
            if (not directory_names.beds_id.is_unique or not directory_names.dbn.is_unique or
                    not directory_names.beds_id.isin(public).all() or
                    not directory_names.dbn.str.fullmatch(r"\d{2}[KMQXR]\d{3}").all() or
                    directory_names.location_name.isna().any()):
                raise ValueError("Expected a one-to-one public BEDS to DBN lookup")
            aliases = {r.beds_id: (r.dbn, r.location_name) for r in directory_names.itertuples()}
    elif not set(schools.school_id).intersection(register):
        raise ValueError("Enrollment records did not match the network's school IDs")
    # Keep source precision for ordering, distance decay and category-specific metrics.
    links = {
        school: [[int(i), minutes] for i, minutes in zip(group.destination, group.walk_min)]
        for school, group in edges.groupby("school_id", sort=False)
    }
    records = []
    for row in schools.itertuples():
        # Keep routing and demand keyed by BEDS even when a public school has a DBN.
        code, name = aliases.get(row.school_id, (row.school_id, row.school_name))
        record = [code, name, row.borough, round(row.x), round(row.y),
                  row.routable, links.get(row.school_id, [])]
        if combined:
            # The combined table's site index is not a DOE building code.
            record.extend([None, int(row.enrollment_k12), row.sector, row.school_id])
        else:
            record.extend([row.building_code, register.get(code, {}).get("enrollment"), "Public", None])
        records.append(record)
    return {
        "coast": coast,
        "schools": records,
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
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--network", type=Path, help="Legacy DOE public-only network directory")
    inputs.add_argument("--combined", type=Path, help="Routed NYSED schools.csv, pois.csv and links.csv")
    parser.add_argument("--school-names", type=Path, help="Public school beds_id,dbn,location_name CSV")
    parser.add_argument("--output", type=Path, help="Standalone HTML path")
    parser.add_argument("--enrollment", type=Path,
                        default=ROOT / "data/advan_forecast/school_network" / DOE_FILE,
                        help="NYCPS Demographic Snapshot or the 2025–26 school enrollment CSV")
    parser.add_argument("--boundaries", type=Path, default=ROOT / "data/advan_forecast/nyc_boroughs.geojson")
    parser.add_argument("--publish-network", action="store_true",
                        help="Export the authorized network data and viewer to the Pages directory")
    args = parser.parse_args()
    docs = ROOT / "docs"
    if args.school_names and not args.combined:
        parser.error("--school-names requires --combined")
    if args.combined:
        network = map_data(args.combined, coast_data(args.boundaries), school_names=args.school_names)
    elif args.network:
        network = map_data(args.network, coast_data(args.boundaries), enrollment_table(args.enrollment))
    else:
        # Template-only edits should keep the published cohort and its school IDs intact.
        network = json.loads((docs / "network.json").read_text(encoding="utf-8"))
    output = args.output or (args.network or RESULTS) / "nyc_school_walk15_map.html"
    write_map(output, network)
    if args.publish_network:
        docs.mkdir(exist_ok=True)
        payload = json.dumps(network, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        (docs / "network.json").write_bytes(payload)
        version = hashlib.sha256(payload).hexdigest()[:12]
        write_map(docs / "index.html", {"coast": network["coast"], "schools": [], "places": []},
                  hosted_network=f"./network.json?v={version}")


if __name__ == "__main__":
    main()

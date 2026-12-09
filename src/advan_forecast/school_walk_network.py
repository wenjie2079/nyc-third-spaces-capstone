"""Build the 15-minute school-to-observed-candidate bipartite network."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen

import networkx as nx
import numpy as np
import osmium
import pandas as pd
from pyproj import Transformer
import shapefile
from shapely import STRtree, linestrings, make_valid, points, transform
from shapely.geometry import Point, shape

from prepare import BOROUGHS, CATEGORIES, WORKSPACE


INPUTS = {
    "nyc_school_points.zip": "https://data.cityofnewyork.us/download/jfju-ynrr/application/zip",
    "NewYork.osm.pbf": "https://download.bbbike.org/osm/bbbike/NewYork/NewYork.osm.pbf",
    "nyc_parks.geojson": "https://data.cityofnewyork.us/resource/enfh-gkve.geojson?$limit=10000",
}
PROJECT = Transformer.from_crs("EPSG:4326", "EPSG:26918", always_xy=True)
SPEED_KMH = 4.8
MAX_MINUTES = 15
MAX_DISTANCE = SPEED_KMH * 1000 / 60 * MAX_MINUTES
MAX_CONNECTOR = 100
RESTRICTED = {"no", "private", "destination", "customers", "permit", "delivery"}
WALKABLE = {
    "residential", "living_street", "unclassified", "tertiary", "secondary", "primary",
    "tertiary_link", "secondary_link", "primary_link", "service", "pedestrian",
    "footway", "path", "steps", "track", "corridor", "crossing",
}
SCHOOL_BOROUGHS = {"X": "Bronx", "K": "Brooklyn", "M": "Manhattan",
                   "Q": "Queens", "R": "Staten Island"}


def download_missing(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, url in INPUTS.items():
        destination = directory / name
        if not destination.exists():
            partial = destination.with_suffix(destination.suffix + ".partial")
            with urlopen(url, timeout=60) as response, partial.open("wb") as stream:
                copyfileobj(response, stream)
            partial.replace(destination)


def read_locations(school_path, observed_path):
    with shapefile.Reader(str(school_path)) as source:
        schools = pd.DataFrame(record.as_dict() for record in source.records()).rename(
            columns={"ATS": "school_id", "Building_C": "building_code", "Name": "school_name",
                     "Geographic": "district", "Latitude": "lat", "Longitude": "lon"})
    schools = schools[["school_id", "building_code", "school_name", "district", "lat", "lon"]].copy()
    schools["borough"] = schools.building_code.str[0].map(SCHOOL_BOROUGHS)
    observed = pd.read_csv(observed_path, dtype={"id_store": str, "naics": str, "county": str})
    candidates = observed.loc[observed.observed_candidate,
                              ["id_store", "naics", "county", "lat", "lon"]].reset_index(drop=True)
    candidates["borough"] = candidates.county.map(BOROUGHS)
    candidates["category"] = candidates.naics.map(CATEGORIES)
    for frame, identifier in [(schools, "school_id"), (candidates, "id_store")]:
        if (frame.empty or frame[identifier].isna().any() or frame[identifier].duplicated().any()
                or frame.borough.isna().any() or not frame.lon.between(-75, -73).all()
                or not frame.lat.between(40, 42).all()):
            raise ValueError(f"Invalid location data for {identifier}")
        frame["x"], frame["y"] = PROJECT.transform(frame.lon.to_numpy(), frame.lat.to_numpy())
    return schools, candidates


def walkable(tags):
    highway = tags.get("highway")
    foot = tags.get("foot")
    if (highway in {None, "construction", "proposed", "motorway", "motorway_link", "raceway"}
            or tags.get("area") == "yes" or tags.get("indoor") == "yes" or foot in RESTRICTED):
        return False
    if foot in {"yes", "designated", "permissive", "official"}:
        return True
    return highway in WALKABLE and tags.get("access") not in RESTRICTED


def load_streets(path, locations):
    # A reachable path can never leave the endpoint buffer by more than its total length.
    bbox = (locations.lon.min() - .02, locations.lat.min() - .02,
            locations.lon.max() + .02, locations.lat.max() + .02)
    with osmium.io.Reader(str(path)) as reader:
        header = reader.header()
        coverage = header.box()
        if not (coverage.bottom_left.lon <= bbox[0] and coverage.bottom_left.lat <= bbox[1]
                and coverage.top_right.lon >= bbox[2] and coverage.top_right.lat >= bbox[3]):
            raise ValueError("OSM extract does not cover the buffered study area")
        timestamp = header.get("osmosis_replication_timestamp")
    graph = nx.Graph()
    restricted_nodes = set()
    objects = osmium.FileProcessor(path, osmium.osm.NODE | osmium.osm.WAY).with_locations()
    for obj in objects:
        if obj.is_node():
            tags = obj.tags
            foot = tags.get("foot")
            if (foot in RESTRICTED or tags.get("barrier") == "wall"
                    or (tags.get("barrier") and tags.get("access") in RESTRICTED
                        and foot not in {"yes", "designated", "permissive", "official"})):
                restricted_nodes.add(obj.id)
            continue
        if not walkable(obj.tags):
            continue
        refs = list(obj.nodes)
        if any(not n.location.valid() for n in refs) or not any(
            bbox[0] <= n.lon <= bbox[2] and bbox[1] <= n.lat <= bbox[3] for n in refs
        ):
            continue
        ids = [n.ref for n in refs]
        coordinates = np.column_stack(PROJECT.transform([n.lon for n in refs], [n.lat for n in refs]))
        graph.add_nodes_from((key, {"x": float(x), "y": float(y)}) for key, (x, y) in zip(ids, coordinates))
        lengths = np.linalg.norm(np.diff(coordinates, axis=0), axis=1)
        at_grade = (obj.tags.get("bridge") in {None, "no"} and obj.tags.get("tunnel") in {None, "no"})
        graph.add_edges_from(
            (u, v, {"weight": float(length), "park_crossing": at_grade})
            for u, v, length in zip(ids, ids[1:], lengths)
            if u != v and u not in restricted_nodes and v not in restricted_nodes
        )
    graph.remove_nodes_from(list(nx.isolates(graph)))
    edges = list(graph.edges)
    lines = linestrings([
        [(graph.nodes[node]["x"], graph.nodes[node]["y"]) for node in edge] for edge in edges
    ])
    return graph, edges, lines, timestamp


@dataclass(frozen=True)
class Access:
    edge: int
    offset: float
    length: float
    connector: float

    def endpoints(self, edges):
        u, v = edges[self.edge]
        return ((u, self.connector + self.offset), (v, self.connector + self.length - self.offset))


def snap(frame, tree, lines):
    locations = points(frame.x, frame.y)
    indices, distances = tree.query_nearest(locations, all_matches=False, return_distance=True)
    return [Access(int(edge), lines[edge].project(locations[i]), lines[edge].length, float(distance))
            for (i, edge), distance in zip(indices.T, distances)]


def park_entrances(source, candidates, tree, lines, graph, edges):
    features = json.loads(source.read_text(encoding="utf-8"))["features"]
    parks = [shape(feature["geometry"]) for feature in features if feature["geometry"]]
    parks = [transform(geometry, PROJECT.transform, interleaved=False) for geometry in make_valid(parks)]
    parks = [park for park in parks if park.area >= 100_000]
    indices = np.flatnonzero(candidates.naics.eq("712190"))
    poi, park = STRtree(parks).query(points(candidates.x.iloc[indices], candidates.y.iloc[indices]),
                                     predicate="within")
    point_counts, park_counts = Counter(poi), Counter(park)
    access = {}
    for i, j in zip(poi, park):
        # Avoid treating distinct mapped POIs inside the same property as one entrance destination.
        if point_counts[i] != 1 or park_counts[j] != 1:
            continue
        boundary = parks[j].boundary
        entrances = []
        for edge in tree.query(boundary, predicate="crosses"):
            if not graph.edges[edges[edge]]["park_crossing"]:
                continue
            crossing = lines[edge].intersection(boundary)
            crossing_points = [crossing] if isinstance(crossing, Point) else getattr(crossing, "geoms", ())
            for point in crossing_points:
                if isinstance(point, Point):
                    entrances.append(Access(int(edge), lines[edge].project(point), lines[edge].length, 0.0))
        if entrances:
            access[int(indices[i])] = entrances
    return access


def route_pairs(graph, edges, school_access, destination_access):
    by_node, by_edge = defaultdict(list), defaultdict(list)
    for idx, access_points in enumerate(destination_access):
        for access in access_points:
            for node, distance in access.endpoints(edges):
                by_node[node].append((idx, distance))
            by_edge[access.edge].append((idx, access))
    rows = []
    cached = {}
    for i, start in enumerate(school_access):
        if start.connector > MAX_CONNECTOR:
            continue
        distances = cached.get(start)
        if distances is None:
            distances = {}
            for node, first_leg in start.endpoints(edges):
                for end, path_length in nx.single_source_dijkstra_path_length(
                    graph, node, cutoff=MAX_DISTANCE - first_leg
                ).items():
                    for j, last_leg in by_node.get(end, ()):
                        distance = first_leg + path_length + last_leg
                        if distance <= MAX_DISTANCE and distance < distances.get(j, np.inf):
                            distances[j] = distance
            for j, finish in by_edge[start.edge]:
                distance = start.connector + abs(start.offset - finish.offset) + finish.connector
                if distance <= MAX_DISTANCE and distance < distances.get(j, np.inf):
                    distances[j] = distance
            cached[start] = distances
        rows.extend((i, j, meters) for j, meters in sorted(distances.items()))
    return pd.DataFrame(rows, columns=["school_index", "poi_index", "walk_m"])


def write_outputs(out, schools, candidates, pairs, metadata):
    out.mkdir(parents=True, exist_ok=True)
    candidates["accessible_schools_15min"] = pairs.poi_index.value_counts().reindex(
        candidates.index, fill_value=0)
    schools["reachable_candidates_15min"] = pairs.school_index.value_counts().reindex(schools.index, fill_value=0)
    pairs["school_id"] = schools.school_id.iloc[pairs.school_index].to_numpy()
    pairs["id_store"] = candidates.id_store.iloc[pairs.poi_index].to_numpy()
    pairs["category"] = candidates.category.iloc[pairs.poi_index].to_numpy()
    pairs["walk_min"] = pairs.walk_m / (SPEED_KMH * 1000 / 60)
    schools["nearest_reachable_min"] = pairs.groupby("school_index").walk_min.min()
    schools["reachable_categories_15min"] = pairs.groupby("school_index").category.nunique().reindex(
        schools.index, fill_value=0)
    assert not pairs.duplicated(["school_id", "id_store"]).any() and pairs.walk_min.le(MAX_MINUTES).all()
    edge_list = pairs[["school_id", "id_store", "category", "walk_m", "walk_min"]]
    edge_list.to_csv(out / "school_poi_edges_15min.csv", index=False, float_format="%.6f")
    schools.drop(columns=["x", "y"]).to_csv(out / "school_nodes_15min.csv", index=False)
    candidates.drop(columns=["x", "y"]).to_csv(out / "candidate_nodes_15min.csv", index=False)
    bipartite = nx.Graph(**metadata)
    for frame, identifier, prefix, kind in [
        (schools, "school_id", "school", 0), (candidates, "id_store", "poi", 1)
    ]:
        for attrs in frame.drop(columns=["x", "y"]).to_dict("records"):
            bipartite.add_node(f"{prefix}:{attrs[identifier]}", bipartite=kind,
                               **{k: v for k, v in attrs.items() if pd.notna(v)})
    for edge in edge_list.itertuples(index=False):
        bipartite.add_edge(f"school:{edge.school_id}", f"poi:{edge.id_store}", category=edge.category,
                           walk_m=edge.walk_m, walk_min=edge.walk_min)
    nx.write_graphml(bipartite, out / "nyc_school_third_space_walk15.graphml")
    summary = schools.groupby("borough").agg(
        schools=("school_id", "size"),
        routable_schools=("routable", "sum"),
        schools_with_reachable_candidate=("reachable_candidates_15min", lambda s: s.gt(0).sum()),
        median_reachable_candidates=("reachable_candidates_15min", "median"),
    )
    summary.to_csv(out / "borough_coverage_15min.csv")
    print(summary.to_string())
    print(f"{len(schools):,} school records, {len(candidates):,} candidates, {len(edge_list):,} edges.")
    print(f"Unmatched: {(~schools.routable).sum()} school records and {(~candidates.routable).sum()} candidates.")
    print(f"Park entrance routing: {candidates.access_mode.eq('mapped_park_crossing').sum()} candidates.")


def build(data, observed, out):
    download_missing(data)
    schools, candidates = read_locations(data / "nyc_school_points.zip", observed)
    graph, edges, lines, timestamp = load_streets(data / "NewYork.osm.pbf", pd.concat([schools, candidates]))
    print(f"OSM {timestamp}: {graph.number_of_nodes():,} walking nodes, {len(edges):,} segments.",
          flush=True)
    tree = STRtree(lines)
    school_access = snap(schools, tree, lines)
    poi_access = snap(candidates, tree, lines)
    parks = park_entrances(data / "nyc_parks.geojson", candidates, tree, lines, graph, edges)
    destinations = [
        parks[i] if i in parks else [access] if access.connector <= MAX_CONNECTOR else []
        for i, access in enumerate(poi_access)
    ]
    schools["snap_m"] = [access.connector for access in school_access]
    schools["routable"] = schools.snap_m.le(MAX_CONNECTOR)
    candidates["point_snap_m"] = [access.connector for access in poi_access]
    candidates["routable"] = [bool(access) for access in destinations]
    candidates["access_mode"] = [
        "mapped_park_crossing" if i in parks else "poi_point" if destinations[i] else "unmatched"
        for i in range(len(candidates))
    ]
    pairs = route_pairs(graph, edges, school_access, destinations)
    metadata = {"max_minutes": MAX_MINUTES, "walk_speed_kmh": SPEED_KMH,
                "connector_limit_m": MAX_CONNECTOR, "osm_snapshot": timestamp}
    write_outputs(out, schools, candidates, pairs, metadata)
    metadata["public_inputs"] = {}
    for name, url in INPUTS.items():
        with (data / name).open("rb") as source:
            metadata["public_inputs"][name] = {"url": url, "sha256": hashlib.file_digest(source, "sha256").hexdigest()}
    (out / "network_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=WORKSPACE / "data" / "advan_forecast" / "school_network")
    parser.add_argument("--observed", type=Path,
                        default=WORKSPACE / "outputs" / "advan_forecast" / "2026_observed_candidates.csv")
    parser.add_argument("--out", type=Path, default=WORKSPACE / "outputs" / "advan_forecast" / "school_network")
    args = parser.parse_args()
    build(args.data, args.observed, args.out)

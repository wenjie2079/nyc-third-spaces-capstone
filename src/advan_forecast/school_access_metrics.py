"""Measure access to observed candidates at every school in the 15-minute network.

Use --network for a folder containing the original three network CSVs.
The enrollment input may be the original NYCPS XLSX or the exported DBN extract.
"""
import argparse
import csv
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
DOE_FILE = "demographic-snapshot-2021-22-to-2025-26-public.xlsx"
DOE_URL = "https://infohub.nyced.org/docs/default-source/default-document-library/" + DOE_FILE
YEAR = "2025-26"
HALF_LIVES = (5, 10, 15)


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def verify(test, message):
    if not test:
        raise ValueError(message)


def unique(rows, key):
    result = {r[key]: r for r in rows}
    verify(len(result) == len(rows) and all(result), f"Missing or duplicate {key}")
    return result


def enrollment_table(path):
    if path.suffix.lower() == ".csv":
        rows = read(path)
        for r in rows:
            verify(r["year"] == YEAR, "Wrong enrollment year")
            r["enrollment"] = int(r["enrollment"])
    else:
        from openpyxl import load_workbook
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urlopen(DOE_URL, timeout=90) as response:
                content = response.read()
            verify(content.startswith(b"PK"), "Invalid DOE file")
            path.write_bytes(content)
        wb = load_workbook(path, data_only=True, read_only=True)
        try:
            it = wb["School"].iter_rows(max_col=4, values_only=True)
            verify(next(it) == ("DBN", "School Name", "Year", "Total Enrollment"), "Unexpected columns")
            rows = []
            for dbn, name, year, n in it:
                if year == YEAR:
                    verify(n is not None and n == int(n), f"Missing or invalid enrollment at {dbn}")
                    rows.append(dict(school_id=dbn, doe_name=name, year=year, enrollment=int(n)))
        finally:
            wb.close()
    verify(rows and all(r["enrollment"] > 0 for r in rows), "Check enrollment source")
    return unique(rows, "school_id")


def middle(values):
    values = [x for x in values if x is not None]
    return median(values) if values else None


def decay(links, half_life):
    return math.fsum(2 ** (-t / half_life) for t, _ in links)


def analyze(schools, pois, edges, register):
    routes = {i: [] for i in schools}
    origins = {j: set() for j in pois}
    for edge in edges:
        i, j = edge["school_id"], edge["id_store"]
        t = float(edge["walk_min"])
        verify(i in schools and j in pois and i not in origins[j], "Unknown endpoint or duplicate edge")
        verify(0 <= t <= 15 and abs(float(edge["walk_m"]) / 80 - t) < 1e-6, "Bad walking time")
        verify(pois[j]["category"] == edge["category"], "Inconsistent category")
        verify(schools[i]["routable"] == pois[j]["routable"] == "True", "Unmatched endpoint in edge list")
        routes[i].append((t, j))
        origins[j].add(i)
    for row in routes.values():
        row.sort()
    counts = {i: len(v) for i, v in routes.items()}
    enrollment = {i: register[i]["enrollment"] for i in register.keys() & schools.keys()}
    supply, unknown, impact = {}, {}, []
    for j, src in origins.items():
        verify(len(src) == int(pois[j]["accessible_schools_15min"]), "POI degree mismatch")
        demand = sum(enrollment[i] for i in src if i in enrollment)
        unknown[j] = len(src - enrollment.keys())
        supply[j] = 1000 / demand if demand else None
        sole = sorted(i for i in src if counts[i] == 1)
        impact.append(dict(id_store=j, category=pois[j]["category"], borough=pois[j]["borough"],
                           lat=float(pois[j]["lat"]), lon=float(pois[j]["lon"]),
                           routable=pois[j]["routable"] == "True", schools=len(src),
                           buildings=len({schools[i]["building_code"] for i in src}),
                           known_students=demand, missing_schools=unknown[j],
                           supply_per_1000=supply[j], sole_schools=len(sole),
                           sole_buildings=len({schools[i]["building_code"] for i in sole}),
                           sole_known_students=sum(enrollment[i] for i in sole if i in enrollment),
                           sole_unknown=sum(i not in enrollment for i in sole), sole_dbns=", ".join(sole)))
    results = []
    for i, row in schools.items():
        route = routes[i]
        n = len(route)
        ok = row["routable"] == "True"
        verify(row["routable"] in ("True", "False") and n == int(row["reachable_candidates_15min"]), "School degree mismatch")
        cats = Counter(pois[j]["category"] for _, j in route)
        verify(len(cats) == int(row["reachable_categories_15min"]), "Category count mismatch")
        if n:
            verify(abs(float(row["nearest_reachable_min"]) - route[0][0]) < 1e-6, "Nearest time mismatch")
        status = ("No route match" if not ok else "No candidate" if not n else
                  "One candidate" if n == 1 else "Multiple")
        first, j1 = route[0] if route else (None, None)
        second, j2 = route[1] if n > 1 else (None, None)
        g5, g, g15 = [decay(route, h) if ok else None for h in HALF_LIVES]
        diversity = math.fsum(-(k / n) * math.log(k / n) for k in cats.values()) if n else None
        unresolved = sum(supply[j] is None for _, j in route)
        fca = math.fsum(supply[j] for _, j in route) if ok and not unresolved else None
        exposed = sum(unknown[j] > 0 for _, j in route)
        scope = ("No route match" if not ok else "No known demand" if unresolved else
                 "Location only" if i not in enrollment else "Partial demand" if exposed else "Matched")
        results.append(dict(
            school_id=i, school_name=row["school_name"], borough=row["borough"], building_code=row["building_code"],
            status=status, degree=n if ok else None, gravity=g, shannon=diversity,
            backups=n-1 if n else None, fca=fca, enrollment=enrollment.get(i), fca_scope=scope,
            categories=len(cats) if ok else None, nearest_min=first, second_min=second,
            extra_min=second-first if n>1 else None,
            remaining_gravity_share=decay(route[1:], 10)/g if n else None,
            nearest_id=j1, nearest_category=pois[j1]["category"] if n else None,
            second_id=j2, second_category=pois[j2]["category"] if n>1 else None,
            unknown_demand_pois=exposed if ok else None, missing_demand_pois=unresolved if ok else None,
            count_5min=sum(t<=5 for t,j in route) if ok else None,
            count_10min=sum(t<=10 for t,j in route) if ok else None,
            gravity_half5=g5, gravity_half15=g15, district=row["district"],
            lat=float(row["lat"]), lon=float(row["lon"]), connector_m=float(row["snap_m"]),
            enrollment_name=register[i]["doe_name"] if i in register else None,
            category_counts=json.dumps(dict(sorted(cats.items())), ensure_ascii=False) if ok else None))
    return results, impact


def summarize(rows, name):
    valid = [r for r in rows if r["degree"] is not None]
    matched = [r for r in valid if r["enrollment"] is not None]
    low = [r for r in matched if r["degree"] <= 1]
    return dict(borough=name, records=len(rows), routable=len(valid),
                unmatched_routes=len(rows)-len(valid), no_candidate=sum(r["degree"]==0 for r in valid),
                single_candidate=sum(r["degree"]==1 for r in valid),
                single_category=sum(r["categories"]==1 for r in valid),
                median_degree=middle(r["degree"] for r in valid), median_gravity=middle(r["gravity"] for r in valid),
                median_shannon=middle(r["shannon"] for r in valid), median_backups=middle(r["backups"] for r in valid),
                median_extra_min=middle(r["extra_min"] for r in valid),
                median_retained=middle(r["remaining_gravity_share"] for r in valid),
                median_fca=middle(r["fca"] for r in matched), matched_routable=len(matched),
                known_students=sum(r["enrollment"] for r in matched),
                students_zero=sum(r["enrollment"] for r in low if r["degree"]==0),
                students_one=sum(r["enrollment"] for r in low if r["degree"]==1),
                students_zero_or_one=sum(r["enrollment"] for r in low),
                matched_partial=sum(r["fca_scope"]=="Partial demand" for r in matched),
                covered_5=sum(r["count_5min"]>0 for r in valid),
                covered_10=sum(r["count_10min"]>0 for r in valid),
                covered_15=sum(r["degree"]>0 for r in valid))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", type=Path, default=ROOT/"outputs/advan_forecast/school_network")
    parser.add_argument("--enrollment", type=Path, default=ROOT/"data/advan_forecast/school_network"/DOE_FILE)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--extra-edges", type=Path, help="Separate origin-only sensitivity test for the two unmatched schools")
    args = parser.parse_args()
    if args.extra_edges and not args.out:
        parser.error("Specify a separate output directory to run the sensitivity test.")
    d = args.network
    out = args.out or d/"metrics"
    out.mkdir(parents=True,exist_ok=True)
    files = [d/"school_nodes_15min.csv", d/"candidate_nodes_15min.csv", d/"school_poi_edges_15min.csv", args.enrollment]
    schools = unique(read(files[0]), "school_id")
    pois = unique(read(files[1]), "id_store")
    edges = read(files[2])
    register = enrollment_table(args.enrollment)
    rows, impact = analyze(schools, pois, edges, register)
    if args.extra_edges:
        files.append(args.extra_edges)
        extra = read(args.extra_edges)
        changed = {k for k, v in schools.items() if v["routable"] == "False"}
        verify(changed == {"26Q067","26Q566"} and all(e["school_id"] in changed for e in extra), "Unexpected sensitivity inputs")
        for i in changed:
            sub = [a for a in extra if a["school_id"]==i]
            schools[i].update(routable="True", reachable_candidates_15min=len(sub),
                    reachable_categories_15min=len({r["category"] for r in sub}),
                    nearest_reachable_min=min((float(r["walk_min"]) for r in sub),default=None))
        for a in extra:
            p = pois[a["id_store"]]
            p["accessible_schools_15min"] = int(p["accessible_schools_15min"])+1
        edges.extend(extra)
        rows, impact = analyze(schools, pois, edges, register)
    summary = [summarize([r for r in rows if r["borough"]==b], b) for b in sorted({r["borough"] for r in rows})]
    summary.append(summarize(rows,"NYC"))
    check = math.fsum(r["fca"]*r["enrollment"]/1000 for r in rows if r["enrollment"] and r["degree"] is not None)
    verify(math.isclose(check, sum(r["known_students"]>0 for r in impact), abs_tol=1e-8), "2SFCA conservation failed")
    verify(sum(r["sole_schools"] for r in impact)==summary[-1]["single_candidate"], "Removal check failed")
    audit = dict(input_sha256={f.name:sha256(f.read_bytes()).hexdigest() for f in files},
        enrollment_url=DOE_URL, school_year=YEAR, year_filter="School!A:D", half_lives_minutes=HALF_LIVES,
        primary_half_life=10, maximum_walk_minutes=15, poi_supply_units=1,
        school_connector_limit=125 if args.extra_edges else 100, poi_connector_limit=100,
        enrollment_dbns=len(register), network_dbns=len(schools),
        matched_dbns=len(schools.keys()&register.keys()), enrollment_outside_network=len(register.keys()-schools.keys()),
        edges=len(edges), unique_buildings=len({r["building_code"] for r in rows}), poi_supply_check=check,
        pois_exposed_to_unmatched=sum(r["missing_schools"]>0 for r in impact),
        sole_pois=sum(r["sole_schools"]>0 for r in impact), sole_buildings=sum(r["sole_buildings"] for r in impact))
    write(out/"school_metrics.csv",rows)
    write(out/"borough_summary.csv",summary)
    write(out/"poi_closure_impact.csv",sorted(impact,key=lambda r:(-r["sole_buildings"],-r["sole_schools"],r["id_store"])))
    write(out/"nycps_enrollment_2025_26.csv",list(register.values()))
    write(out/"enrollment_outside_network.csv",[register[k] for k in sorted(register.keys()-schools.keys())] or
          [dict(school_id=None,doe_name=None,year=None,enrollment=None)])
    (out/"metadata.json").write_text(json.dumps(audit,indent=2),encoding="utf-8")
    print(json.dumps(summary[-1],indent=2))
    print(json.dumps(audit,indent=2))


if __name__=="__main__":
    main()

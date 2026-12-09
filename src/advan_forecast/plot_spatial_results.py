"""Map observed Advan candidates and the frozen CatBoost forecast."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.path import Path as PlotPath
from matplotlib.patches import Patch, PathPatch, Polygon, Rectangle
import matplotlib.patheffects as path_effects
from matplotlib.collections import PatchCollection
import numpy as np
import pandas as pd
from pyproj import Transformer
import shapefile
from shapely import STRtree, intersection, make_valid, points
from shapely.geometry import shape
from shapely.geometry.polygon import orient

ROOT = Path(__file__).resolve().parents[2]
BOUNDARY_URL = "https://data.cityofnewyork.us/resource/gthc-hcne.geojson?$limit=10"
CBG_URL = "https://www2.census.gov/geo/tiger/TIGER2020/BG/tl_2020_36_bg.zip"
POPULATION_URL = ("https://www2.census.gov/programs-surveys/decennial/2020/data/"
                  "01-Redistricting_File--PL_94-171/New_York/ny2020.pl.zip")
CRS = "EPSG:26918"
PROJECT = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
INK, ACCENT, LAND = "#172c3c", "#215978", "#f6faff"
COUNTIES = {"005": "Bronx", "047": "Brooklyn", "061": "Manhattan",
            "081": "Queens", "085": "Staten Island"}
BOROUGH_LABELS = {
    "Bronx": ((.51, .90), (-73.896, 40.867)),
    "Manhattan": ((.34, .735), (-73.988, 40.764)),
    "Queens": ((.90, .72), (-73.790, 40.746)),
    "Brooklyn": ((.38, .39), (-73.998, 40.655)),
    "Staten Island": ((.135, .41), (-74.161, 40.617)),
}
PALETTE = [LAND, "#b8d7ee", "#73abd4", "#3278ad", "#0e365d"]
RATE_SCALE = 10_000
RATE_BREAKS = [1, 5, 10, 20]
RATE_LABELS = ["0 to 1", ">1 to <5", "5 to <10", "10 to <20", "20 or more"]
MIN_CBG_POPULATION = 1_000
EXCLUDED_FILL = "#e3e4e5"
TOP_K = 100
LEADING_RANKS = 25


def get_boundaries(path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(BOUNDARY_URL, timeout=45) as response:
            data = response.read()
        parsed = json.loads(data)
        if len(parsed["features"]) != 5:
            raise ValueError("Expected five NYC borough boundaries")
        path.write_bytes(data)
    features = json.loads(path.read_text(encoding="utf-8"))["features"]
    expected = set(COUNTIES.values())
    if {f["properties"]["boroname"] for f in features} != expected:
        raise ValueError("Boundary file must contain New York City's five boroughs")
    return {f["properties"]["boroname"]: shape(f["geometry"]) for f in features}


def cache_download(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=60) as response:
            data = response.read()
        path.write_bytes(data)


def read_population(path, geoids):
    cache_download(POPULATION_URL, path)
    populations = {}
    with ZipFile(path) as archive, archive.open("nygeo2020.pl") as geoheader:
        for line in geoheader:
            fields = line.split(b"|")
            # The PL 94-171 geoheader stores SUMLEV, GEOCODE and POP100 in fields 3, 10 and 91.
            if fields[2] != b"150":
                continue
            geoid = fields[9].decode("ascii")
            if geoid.startswith("36") and geoid[2:5] in COUNTIES:
                if geoid in populations:
                    raise ValueError(f"Duplicate population record for block group {geoid}")
                populations[geoid] = int(fields[90])
    if set(geoids) != populations.keys() or min(populations.values()) < 0:
        raise ValueError("2020 Census population records must match the block-group boundaries")
    return np.array([populations[geoid] for geoid in geoids])


def polygons(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == "Polygon":
        yield orient(geometry, sign=1)
    elif geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        for part in geometry.geoms:
            yield from polygons(part)


def polygon_patches(geometries):
    patches = []
    for geometry in geometries:
        for poly in polygons(geometry):
            rings = [poly.exterior, *poly.interiors]
            vertices, codes = [], []
            for ring in rings:
                lon, lat = np.asarray(ring.coords).T
                x, y = PROJECT.transform(lon, lat)
                vertices.extend(zip(x, y))
                codes.extend([PlotPath.MOVETO] + [PlotPath.LINETO] * (len(x)-2) + [PlotPath.CLOSEPOLY])
            patches.append(PlotPath(vertices, codes))
    return patches


def cbg_distribution(path, latest, boroughs):
    cache_download(CBG_URL, path)
    with shapefile.Reader(str(path)) as source:
        records = [item for item in source.iterShapeRecords()
                   if item.record.STATEFP == "36" and item.record.COUNTYFP in COUNTIES]
    counties = np.array([item.record.COUNTYFP for item in records])
    if set(counties) != set(COUNTIES):
        raise ValueError("Expected 2020 Census block group boundaries for all five boroughs")
    area_km2 = np.array([item.record.ALAND for item in records]) / 1e6
    geoms = make_valid([shape(item.shape.__geo_interface__) for item in records])
    poi_idx, cbg_idx = STRtree(geoms).query(points(latest.lon, latest.lat), predicate="within")
    matches = np.bincount(poi_idx, minlength=len(latest))
    if not (matches == 1).all():
        raise ValueError(f"{(matches == 0).sum()} unmatched POIs and {(matches > 1).sum()} ambiguous POIs")
    counts = np.bincount(cbg_idx, minlength=len(geoms))
    clipped = geoms.copy()
    for county, borough in COUNTIES.items():
        mask = (counties == county) & (area_km2 > 0)
        coastline = boroughs[borough].simplify(.000025, preserve_topology=True)
        clipped[mask] = intersection(geoms[mask], coastline)
    geoids = [item.record.GEOID for item in records]
    return clipped, counts, area_km2, geoids


def project(frame):
    frame = frame.copy()
    valid = frame.lon.between(-180,180) & frame.lat.between(-90,90)
    if not valid.all():
        raise ValueError(f"{(~valid).sum()} candidate rows lack valid coordinates")
    frame["x"], frame["y"] = PROJECT.transform(frame.lon.to_numpy(), frame.lat.to_numpy())
    return frame


def draw_map(ax, paths, extent, inset=False):
    ax.set_facecolor("white")
    ax.add_collection(PatchCollection([PathPatch(p) for p in paths], facecolor=LAND,
                                      edgecolor="#8c9da6", linewidth=.45, zorder=1))
    ax.set(xlim=extent[:2], ylim=extent[2:], aspect="equal", xticks=[], yticks=[])
    for spine in ax.spines.values():
        spine.set_visible(inset)
        spine.set_color(ACCENT)
        spine.set_linewidth(1.3)


def scale_bar(ax, extent, length_km, x_fraction, y_fraction):
    xmin, xmax = extent[:2]
    x = xmin + x_fraction * (xmax - xmin)
    end = x + 1000 * length_km
    transform = ax.get_xaxis_transform()
    ax.plot([x, x, end, end], [y_fraction+.012, y_fraction, y_fraction, y_fraction+.012],
            transform=transform, clip_on=False, color=INK, linewidth=1.25,
            solid_capstyle="butt", zorder=8)
    ax.text((x+end)/2, y_fraction+.018, f"{length_km} km", transform=transform,
            ha="center", va="bottom", fontsize=9, color=INK, clip_on=False)


def north_arrow(ax, extent):
    xmin, xmax, ymin, ymax = extent
    notch = np.array([xmin + .91 * (xmax - xmin), ymin + .934 * (ymax - ymin)])
    lon, lat = PROJECT.transform(*notch, direction="INVERSE")
    north = np.array(PROJECT.transform(lon, lat + .01)) - notch
    north /= np.linalg.norm(north)
    east = np.array([north[1], -north[0]])
    tip = notch + 2250 * north
    base = notch - 1100 * north
    for offset, fill in [(-1160, "white"), (1160, "black")]:
        ax.add_patch(Polygon([tip, base + offset * east, notch], closed=True,
                             facecolor=fill, edgecolor="black", linewidth=1.15, zorder=8))
    ax.annotate("N", xy=base, xytext=(0, -2.5), textcoords="offset points",
                ha="center", va="top", fontsize=12, color="black", zorder=8)


def label_location(ax, name, lonlat, text_position, fontsize=10):
    annotation = ax.annotate(name, xy=PROJECT.transform(*lonlat), xytext=text_position,
                             textcoords="axes fraction", ha="center", va="center",
                             fontsize=fontsize, fontweight="bold", color=INK, zorder=7,
                             arrowprops=dict(arrowstyle="-", color="#647988", lw=.75,
                                             shrinkA=4, shrinkB=0))
    annotation.set_path_effects([path_effects.withStroke(linewidth=2.7, foreground="white")])


def color_handles(labels, palette):
    return [Patch(facecolor=color, edgecolor="#81909b", linewidth=.4, label=label)
            for label, color in zip(labels, palette)]


def map_layout(title, paths, extent):
    fig = plt.figure(figsize=(13, 10), facecolor="white")
    fig.text(.044, .962, title, fontsize=21, fontweight="bold", color=INK, va="top")
    main_ax = fig.add_axes([.033, .062, .688, .826])
    inset = fig.add_axes([.757, .467, .204, .416], anchor="N")
    center_x, center_y = PROJECT.transform(-73.9937, 40.7367)
    zoom = (center_x-2800, center_x+2800, center_y-4100, center_y+4100)
    draw_map(main_ax, paths, extent)
    draw_map(inset, paths, zoom, inset=True)
    for name, (position, lonlat) in BOROUGH_LABELS.items():
        label_location(main_ax, name, lonlat, position)
    north_arrow(main_ax, extent)
    scale_bar(main_ax, extent, 5, .82, .031)
    scale_bar(inset, zoom, 1, .015, -.079)

    x0, x1, y0, y1 = zoom
    locator = Rectangle((x0, y0), x1-x0, y1-y0, fill=False, edgecolor=ACCENT,
                        linewidth=1.45, zorder=8)
    locator.set_path_effects([path_effects.withStroke(linewidth=3.1, foreground="white")])
    main_ax.add_patch(locator)
    main_ax.annotate("b", xy=(x0, y1), xytext=(-5, 4), textcoords="offset points",
                     ha="right", va="bottom", fontweight="bold", color=ACCENT, zorder=9,
                     path_effects=[path_effects.withStroke(linewidth=2.7, foreground="white")])
    label_location(inset, "Midtown", (-73.986, 40.756), (.27, .82), fontsize=9)
    label_location(inset, "Lower Manhattan", (-74.007, 40.711), (.61, .14), fontsize=9)
    fig.text(.047, .887, "a", va="top", color=INK, fontweight="bold", fontsize=13)
    fig.text(.756, .896, "b   Midtown and Lower Manhattan", color=INK, fontweight="bold", fontsize=10)
    return fig, main_ax, inset


def map_legend(fig, handles, title):
    legend = fig.legend(handles=handles, title=title,
                        loc="upper left", bbox_to_anchor=(.755, .422), frameon=False,
                        title_fontsize=11, fontsize=10, labelcolor=INK, labelspacing=.65,
                        borderaxespad=0, alignment="left")
    legend.get_title().set(color=INK, fontweight="bold")


def cbg_population_map(geoms, area_km2, population, classes, paths, extent, period):
    start, end = period
    date_range = f"{start:%b} {start.day} to {end:%b} {end.day}, {end.year}"
    fig, main_ax, inset = map_layout(f"Observed third-space candidates | {date_range}", paths, extent)
    filled, colors = [], []
    for geom, area, residents, color_index in zip(geoms, area_km2, population, classes):
        if area <= 0 and residents == 0:
            continue
        patches = polygon_patches([geom])
        if not patches and residents:
            raise ValueError("A block group with residents disappeared after shoreline clipping")
        color = EXCLUDED_FILL if color_index < 0 else PALETTE[color_index]
        filled.extend(patches)
        colors.extend([color] * len(patches))
    for ax, linewidth in [(main_ax, .20), (inset, .36)]:
        ax.add_collection(PatchCollection([PathPatch(p) for p in filled], facecolor=colors,
                                          edgecolor="#8497a6", linewidth=linewidth, zorder=2))
    handles = color_handles([*RATE_LABELS, f"Excluded (<{MIN_CBG_POPULATION:,} residents)"],
                            [*PALETTE, EXCLUDED_FILL])
    map_legend(fig, handles, f"Candidates per {RATE_SCALE:,}\nresidents")
    return fig


def forecast_map(ranked, paths, extent, period):
    start, end = period
    fig, main_ax, inset = map_layout(
        f"CatBoost forecast | {start:%b %d, %Y} to {end:%b %d, %Y}", paths, extent)
    handles = []
    for group, color, size, label in [
        (ranked[ranked["rank"] <= LEADING_RANKS], "#103d6a", 37, f"1 to {LEADING_RANKS}"),
        (ranked[ranked["rank"] > LEADING_RANKS], "#5999ca", 23, f"{LEADING_RANKS + 1} to {TOP_K}"),
    ]:
        for ax in (main_ax, inset):
            ax.scatter(group.x, group.y, s=size, c=color, edgecolors="white", linewidths=.55,
                       zorder=5 if size == 37 else 4)
        handles.append(Line2D([], [], marker="o", linestyle="none", markerfacecolor=color,
                              markeredgecolor="white", markersize=size ** .5 + 1, label=label))
    map_legend(fig, handles, f"Citywide rank among the\ntop {TOP_K} forecast locations")
    return fig


def save_map(fig, stem, metadata):
    fig.savefig(stem.with_suffix(".pdf"), metadata=metadata, facecolor="white")
    fig.savefig(stem.with_suffix(".png"), dpi=300, facecolor="white")
    plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=ROOT/"outputs/advan_forecast")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--boundaries",type=Path,default=ROOT/"data/advan_forecast/nyc_boroughs.geojson")
    parser.add_argument("--block-groups", type=Path, default=ROOT/"data/advan_forecast/tl_2020_36_bg.zip")
    parser.add_argument("--cbg-per-capita", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--population", type=Path, default=ROOT/"data/advan_forecast/ny2020.pl.zip",
                        help="Local New York PL 94-171 summary file ZIP")
    args=parser.parse_args()
    boroughs=get_boundaries(args.boundaries)
    paths=polygon_patches(boroughs.values())
    year = args.year
    observed = pd.read_csv(args.results / f"{year}_observed_candidates.csv",
                           dtype={"id_store": str}, parse_dates=["observed_start", "observed_end"])
    periods = observed[["observed_start", "observed_end"]].drop_duplicates()
    if len(periods) != 1 or not periods.iloc[0].dt.year.eq(year).all():
        raise ValueError(f"Expected one observed period within {year}")
    period = tuple(periods.iloc[0])
    candidates = project(observed.loc[observed.observed_candidate])
    protocol = json.loads((args.results / "frozen_protocol.json").read_text(encoding="utf-8"))
    if not protocol["frozen_method"].startswith("catboost_") or protocol["forecast_weeks"] != 13:
        raise ValueError("Expected the frozen 13-week CatBoost forecast")
    forecast = pd.read_csv(args.results / "latest_candidate_ranking.csv",
                           dtype={"id_store": str}, parse_dates=["forecast_start", "forecast_end"])
    shortlist = project(forecast.nsmallest(TOP_K, "rank"))
    windows = forecast[["forecast_start", "forecast_end"]].drop_duplicates()
    if len(windows) != 1 or not np.array_equal(shortlist["rank"], np.arange(1, TOP_K + 1)):
        raise ValueError(f"Expected one forecast window with a complete top {TOP_K}")
    forecast_period = tuple(windows.iloc[0])
    if forecast_period[1] - forecast_period[0] != pd.Timedelta(weeks=13, days=-1):
        raise ValueError("The forecast window must span 13 calendar weeks")
    xs,ys=np.vstack([p.vertices for p in paths]).T
    extent=(xs.min()-2000,xs.max()+2000,ys.min()-2600,ys.max()+2600)
    for locations in (candidates, shortlist):
        inside = locations.x.between(*extent[:2]) & locations.y.between(*extent[2:])
        if not inside.all():
            raise ValueError(f"{(~inside).sum()} POIs lie outside the map extent. Review their coordinates.")
    geoms, counts, area_km2, geoids = cbg_distribution(args.block_groups, candidates, boroughs)
    metadata = {"Title": f"NYC observed third-space candidates, {year}",
                "Subject": f"Advan Weekly Patterns+ observed from {period[0]:%Y-%m-%d} "
                           f"to {period[1]:%Y-%m-%d}; NYC DCP shoreline-clipped borough boundaries; "
                           "2020 US Census TIGER/Line block groups; NAD83 / UTM 18N (EPSG:26918)"}
    population = read_population(args.population, geoids)
    included = population >= MIN_CBG_POPULATION
    rates = counts[included] * RATE_SCALE / population[included]
    classes = np.full(len(population), -1, dtype=int)
    classes[included] = np.where(rates <= RATE_BREAKS[0], 0,
                                np.searchsorted(RATE_BREAKS, rates, side="right"))
    fig = cbg_population_map(geoms, area_km2, population, classes, paths, extent, period)
    metadata["Subject"] += ("; 2020 US Census PL 94-171 population (POP100)"
                            f"; minimum block group population: {MIN_CBG_POPULATION:,}")
    save_map(fig, args.results / f"{year}_cbg_candidates_per_{RATE_SCALE}_residents", metadata)
    fig = forecast_map(shortlist, paths, extent, forecast_period)
    save_map(fig, args.results / f"{forecast_period[0]:%Y-%m-%d}_catboost_top{TOP_K}",
             {"Title": f"NYC CatBoost forecast: Top {TOP_K} candidates",
              "Subject": f"Advan Weekly Patterns+; {protocol['frozen_method']}; "
                         f"{forecast_period[0]:%Y-%m-%d} to {forecast_period[1]:%Y-%m-%d}; "
                         "NYC DCP borough boundaries; NAD83 / UTM 18N (EPSG:26918)"})
    print(f"Included {included.sum():,} block groups with {counts[included].sum():,} candidates. "
          f"Excluded {(~included).sum():,} block groups with {counts[~included].sum():,} candidates.")
    class_counts = np.bincount(classes[included], minlength=len(RATE_LABELS))
    print(dict(zip(RATE_LABELS, class_counts.tolist())))
    print(f"Mapped {len(shortlist)} CatBoost forecast locations from {len(forecast):,} ranks.")


if __name__=="__main__":
    main()

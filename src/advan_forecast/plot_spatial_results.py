"""Create report maps from locally generated Advan forecast results."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.path import Path as PlotPath
from matplotlib.patches import Patch, PathPatch, Rectangle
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
INK, LAND, WATER = "#192c3a", "#eeefea", "#f7fafb"
COUNTIES = {"005": "Bronx", "047": "Brooklyn", "061": "Manhattan",
            "081": "Queens", "085": "Staten Island"}
BOROUGH_LABELS = {
    "Bronx": (-73.842, 40.883), "Manhattan": (-74.037, 40.785),
    "Queens": (-73.766, 40.715), "Brooklyn": (-73.925, 40.625),
    "Staten\nIsland": (-74.154, 40.571),
}
GRID_BINS = [1, 6, 16, 31, 61, 121, np.inf]
GRID_LABELS = ["1-5", "6-15", "16-30", "31-60", "61-120", "121+"]
DENSITY_BINS = [0, 20, 50, 100, 250, 500, np.inf]
DENSITY_LABELS = ["0", ">0-<20", "20-<50", "50-<100", "100-<250", "250-<500", "500+"]
PALETTE = ["#e1edf4", "#bbd8e9", "#82b9d6", "#438cba", "#246397", "#103f67"]
RATE_BINS = [0, 1, 2, 5, 10, 20, np.inf]
RATE_LABELS = ["0", ">0 to <1", "1 to <2", "2 to <5", "5 to <10", "10 to <20", "20 or more"]
MIN_CBG_POPULATION = 1_000
EXCLUDED_FILL = "#e5e5e1"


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
        raise ValueError(f"{(~valid).sum()} forecast rows lack valid coordinates")
    frame["x"], frame["y"] = PROJECT.transform(frame.lon.to_numpy(), frame.lat.to_numpy())
    return frame


def draw_base(ax, paths, extent):
    ax.set_facecolor(WATER)
    ax.add_collection(PatchCollection([PathPatch(p) for p in paths], facecolor=LAND,
                                      edgecolor="#8c9da6", linewidth=.55, zorder=1))
    ax.set(xlim=extent[:2], ylim=extent[2:], aspect="equal", xticks=[], yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#c3cdd2")
        spine.set_linewidth(.7)
    for name,(lon,lat) in BOROUGH_LABELS.items():
        x,y=PROJECT.transform(lon,lat)
        ax.text(x,y,name,ha="center",va="center",fontsize=9,fontweight="bold",
                color=INK,zorder=6,bbox=dict(facecolor=WATER,alpha=.88,edgecolor="none",pad=1.6))


def map_tools(ax, extent):
    xmin,xmax,ymin,ymax=extent
    width,height=xmax-xmin,ymax-ymin
    x,y=xmin+width*.065,ymin+height*.071
    length=5000
    ax.plot([x,x+length],[y,y],color=INK,lw=1.5,zorder=10,solid_capstyle="butt")
    for pos in (x,x+length):
        ax.plot([pos,pos],[y-280,y+280],color=INK,lw=.8,zorder=10)
    ax.text(x,y+500,"0",ha="center",fontsize=8,color=INK,zorder=10)
    ax.text(x+length,y+500,"5 km",ha="center",fontsize=8,color=INK,zorder=10)
    nx=xmin+.92*width
    ny=ymin+.85*height
    ax.annotate("",xy=(nx,ny+.07*height),xytext=(nx,ny),
                arrowprops=dict(arrowstyle="-|>",color=INK,lw=1.3),zorder=10)
    ax.text(nx,ny+.075*height,"GN",ha="center",va="bottom",fontsize=8,
            color=INK,fontweight="bold")


def map_pair(headline, paths, extent):
    fig, axes = plt.subplots(1, 2, figsize=(14, 7.9), facecolor="white")
    fig.subplots_adjust(left=.052, right=.948, bottom=.18, top=.846, wspace=.07)
    fig.text(.052, .955, headline, fontsize=24, fontweight="bold", color=INK, va="top")
    for ax in axes:
        draw_base(ax, paths, extent)
        map_tools(ax, extent)
    return fig, axes


def panel_legend(ax, title, handles, columns):
    legend = ax.legend(handles=handles, title=title, loc="upper center",
                       bbox_to_anchor=(.5, -.034), ncol=columns, frameon=False,
                       fontsize=8.5, title_fontsize=9.5, labelcolor=INK,
                       columnspacing=.85, handletextpad=.45, borderaxespad=0)
    legend.get_title().set_color(INK)


def color_handles(labels, palette):
    return [Patch(facecolor=color, edgecolor="#81909b", linewidth=.4, label=label)
            for label, color in zip(labels, palette)]


def overview(latest, paths, extent, year):
    fig, (ax1, ax2) = map_pair(f"Potential third spaces in NYC | Late {year}", paths, extent)
    top=latest.nsmallest(100,"rank")
    xy=np.floor(latest[["x","y"]].to_numpy()/1000).astype(int)
    grid=pd.DataFrame(xy,columns=["x","y"]).value_counts()
    color=ListedColormap(PALETTE)
    norm=BoundaryNorm(GRID_BINS,len(PALETTE))
    cells=[Rectangle((x*1000,y*1000),1000,1000) for x,y in grid.index]
    ax1.add_collection(PatchCollection(cells,cmap=color,norm=norm,array=grid.to_numpy(),
                                       edgecolor="white",linewidth=.18,zorder=2))
    ax2.scatter(top.x,top.y,s=26,color="#75438c",edgecolors="white",linewidth=.42,
                alpha=.92,zorder=4)
    ax1.set_title(f"A  All ranked candidates  ({len(latest):,})",loc="left",fontweight="bold",
                  fontsize=13,color=INK,pad=12)
    ax2.set_title("B  Top 100 ranked candidates",loc="left",fontweight="bold",
                  fontsize=13,color=INK,pad=12)
    panel_legend(ax1, "Candidates per 1 × 1 km cell", color_handles(GRID_LABELS, PALETTE), 6)
    panel_legend(ax2, None, [Line2D([], [], marker="o", color="#75438c",
                                   linestyle="", label="One top-ranked candidate")], 1)
    return fig


def cbg_maps(geoms, counts, area_km2, paths, extent, year):
    fig, (ax1, ax2) = map_pair(f"NYC third-space candidates by census block group | Late {year}",
                              paths, extent)
    outlines, filled, centers, sizes = [], [], [], []
    for geom, count, area in zip(geoms, counts, area_km2):
        if area <= 0:
            continue
        patches = polygon_patches([geom])
        if count and not patches:
            raise ValueError("A populated block group with land area disappeared after shoreline clipping")
        outlines.extend(patches)
        density = count / area
        color_index = np.searchsorted(DENSITY_BINS, density, side="right") - 1
        color = PALETTE[color_index] if count else LAND
        filled.extend([color] * len(patches))
        if count and patches:
            center = geom.representative_point()
            centers.append(PROJECT.transform(center.x, center.y))
            sizes.append(count)
    ax1.add_collection(PatchCollection([PathPatch(p) for p in outlines], facecolor="none",
                                       edgecolor="#adb9bd", linewidth=.23, zorder=2))
    ax2.add_collection(PatchCollection([PathPatch(p) for p in outlines], facecolor=filled,
                                       edgecolor="#9fadb5", linewidth=.22, zorder=2))
    x, y = np.array(centers).T
    order = np.argsort(sizes)[::-1]
    symbol_color, size_factor = "#18517e", 1.65
    ax1.scatter(x[order], y[order], s=size_factor*np.array(sizes)[order], color=symbol_color,
                alpha=.66, linewidths=0, zorder=3)
    ax1.set_title("A  Number of candidates", loc="left", fontweight="bold",
                  fontsize=13, color=INK, pad=12)
    ax2.set_title("B  Candidate density", loc="left", fontweight="bold",
                  fontsize=13, color=INK, pad=12)
    handles = [Line2D([], [], marker="o", color=symbol_color, markeredgewidth=0, alpha=.66,
                      markersize=(size_factor*n)**.5, linestyle="", label=str(n))
               for n in (1, 10, 50, 100)]
    panel_legend(ax1, "Candidates per block group", handles, len(handles))
    panel_legend(ax2, "Candidates per km² of land", color_handles(DENSITY_LABELS, [LAND, *PALETTE]), 7)
    return fig


def cbg_population_map(geoms, counts, area_km2, population, paths, extent, year):
    fig = plt.figure(figsize=(10.4, 7.7), facecolor="white")
    fig.text(.055, .952, f"NYC third-space candidates by resident population | Late {year}",
             fontsize=17.5, fontweight="bold", color=INK, va="top")
    ax = fig.add_axes([.055, .07, .7, .8])
    draw_base(ax, paths, extent)
    map_tools(ax, extent)
    filled, colors, excluded = [], [], []
    for geom, count, area, residents in zip(geoms, counts, area_km2, population):
        if area <= 0 and residents == 0:
            continue
        patches = [PathPatch(path) for path in polygon_patches([geom])]
        if not patches and residents:
            raise ValueError("A block group with residents disappeared after shoreline clipping")
        if residents < MIN_CBG_POPULATION:
            excluded.extend(patches)
            continue
        rate = count * 1000 / residents
        color_index = np.searchsorted(RATE_BINS, rate, side="right") - 1
        filled.extend(patches)
        colors.extend([PALETTE[color_index] if count else LAND] * len(patches))
    ax.add_collection(PatchCollection(filled, facecolor=colors, edgecolor="#a0afb7",
                                      linewidth=.24, zorder=2))
    ax.add_collection(PatchCollection(excluded, facecolor=EXCLUDED_FILL,
                                      edgecolor="#82898f", hatch="///", linewidth=.24, zorder=3))
    handles = color_handles(RATE_LABELS, [LAND, *PALETTE])
    handles.append(Patch(facecolor=EXCLUDED_FILL, edgecolor="#82898f", hatch="///",
                         linewidth=.4, label=f"Excluded: <{MIN_CBG_POPULATION:,}\nresidents"))
    legend = fig.legend(handles=handles, title="Candidates per 1,000\n2020 residents",
                        loc="center left", bbox_to_anchor=(.748, .51), frameon=False,
                        title_fontsize=10, fontsize=9, labelcolor=INK, labelspacing=.7)
    legend.get_title().set_color(INK)
    return fig


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=ROOT/"outputs/advan_forecast")
    parser.add_argument("--boundaries",type=Path,default=ROOT/"data/advan_forecast/nyc_boroughs.geojson")
    parser.add_argument("--block-groups", type=Path, default=ROOT/"data/advan_forecast/tl_2020_36_bg.zip")
    parser.add_argument("--cbg-per-capita", action="store_true",
                        help="Write one map using candidates per 1,000 residents")
    parser.add_argument("--population", type=Path, default=ROOT/"data/advan_forecast/ny2020.pl.zip",
                        help="Local New York PL 94-171 summary file ZIP")
    args=parser.parse_args()
    boroughs=get_boundaries(args.boundaries)
    paths=polygon_patches(boroughs.values())
    latest=project(pd.read_csv(args.results/"latest_candidate_ranking.csv",dtype={"id_store":str}))
    years=pd.to_datetime(latest.forecast_start).dt.year.unique()
    if len(years) != 1:
        raise ValueError("Expected a single forecast year")
    year=years[0]
    xs,ys=np.vstack([p.vertices for p in paths]).T
    extent=(xs.min()-2000,xs.max()+2000,ys.min()-2600,ys.max()+2600)
    inside=latest.x.between(*extent[:2]) & latest.y.between(*extent[2:])
    if not inside.all():
        raise ValueError(f"{(~inside).sum()} POIs lie outside the map extent. Review their coordinates.")
    geoms, counts, area_km2, geoids = cbg_distribution(args.block_groups, latest, boroughs)
    metadata = {"Title": f"NYC third-space candidate distribution, {year}",
                "Subject": "Advan Weekly Patterns+; NYC DCP shoreline-clipped borough boundaries; "
                           "2020 US Census TIGER/Line block groups; NAD83 / UTM 18N (EPSG:26918)"}
    if args.cbg_per_capita:
        population = read_population(args.population, geoids)
        fig = cbg_population_map(geoms, counts, area_km2, population, paths, extent, year)
        metadata["Subject"] += ("; 2020 US Census PL 94-171 population (POP100)"
                                f"; minimum block group population: {MIN_CBG_POPULATION:,}")
        stem = args.results/f"{year}_cbg_candidates_per_1000_residents"
        fig.savefig(stem.with_suffix(".pdf"), metadata=metadata, facecolor="white")
        fig.savefig(stem.with_suffix(".png"), dpi=300, facecolor="white")
        plt.close(fig)
        included = population >= MIN_CBG_POPULATION
        print(f"Included {included.sum():,} block groups with {counts[included].sum():,} candidates. "
              f"Excluded {(~included).sum():,} block groups with {counts[~included].sum():,} candidates.")
        return
    if len(latest) < 100:
        raise ValueError("Expected at least 100 ranked candidates for the citywide overview")
    charts=[overview(latest,paths,extent,year),cbg_maps(geoms,counts,area_km2,paths,extent,year)]
    with PdfPages(args.results/f"{year}_spatial_results.pdf",metadata=metadata) as pdf:
        for fig,stem in zip(charts,("forecast_distribution","cbg_distribution")):
            pdf.savefig(fig,facecolor="white")
            fig.savefig(args.results/f"{year}_{stem}.png",dpi=300,facecolor="white")
            plt.close(fig)
    print(f"Mapped {len(latest):,} candidates across {(counts > 0).sum():,} block groups.")
    print(f"Candidates in block groups with zero land area: {counts[area_km2 == 0].sum()}. "
          "Shown on page 1 only.")

if __name__=="__main__":
    main()

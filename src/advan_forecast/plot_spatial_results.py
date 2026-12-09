"""Create report maps from locally generated Advan forecast results."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.path import Path as PlotPath
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.collections import PatchCollection
import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely import points, covers, union_all
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[2]
BOUNDARY_URL = "https://data.cityofnewyork.us/resource/gthc-hcne.geojson?$limit=10"
CRS = "EPSG:26918"
PROJECT = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
INK, MUTED, LAND, WATER = "#192c3a", "#4a5e6d", "#f0f1ed", "#f7fafb"
OUTCOMES = {
    "hit": ("Reached threshold", "#0b736b", "o", 24),
    "below_threshold": ("Below threshold", "#657186", "o", 14),
    "insufficient_data": ("Insufficient follow-up", "#ad6309", "x", 27),
}
BOROUGH_LABELS = {
    "Bronx": (-73.842, 40.883), "Manhattan": (-74.037, 40.785),
    "Queens": (-73.766, 40.715), "Brooklyn": (-73.925, 40.625),
    "Staten\nIsland": (-74.154, 40.571),
}
BINS = [1, 6, 16, 31, 61, 121, np.inf]
BIN_LABELS = ["1–5", "6–15", "16–30", "31–60", "61–120", "121+"]
PALETTE = ["#e1edf4", "#bbd8e9", "#82b9d6", "#438cba", "#246397", "#103f67"]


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
    expected = {"Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island"}
    if {f["properties"]["boroname"] for f in features} != expected:
        raise ValueError("Boundary file must contain New York City's five boroughs")
    return [shape(f["geometry"]) for f in features]


def polygon_patches(geometries):
    patches = []
    for geometry in geometries:
        for poly in geometry.geoms:
            rings = [poly.exterior, *poly.interiors]
            vertices, codes = [], []
            for ring in rings:
                lon, lat = np.asarray(ring.coords).T
                x, y = PROJECT.transform(lon, lat)
                vertices.extend(zip(x, y))
                codes.extend([PlotPath.MOVETO] + [PlotPath.LINETO] * (len(x)-2) + [PlotPath.CLOSEPOLY])
            patches.append(PlotPath(vertices, codes))
    return patches


def read_holdout(directory, weekly):
    top = pd.read_csv(directory / "2026_holdout_top100.csv", dtype={"id_store": str},
                      parse_dates=["forecast_start", "forecast_end"])
    top["week"] = top.forecast_start - pd.Timedelta(days=7)
    db = duckdb.connect()
    db.register("top", top[["id_store", "week"]])
    coordinates = db.execute(
        "select p.id_store, p.week, p.lat, p.lon from read_parquet(?) p "
        "join top t on p.id_store=t.id_store and p.week=t.week::DATE",
        [str(weekly)],
    ).df()
    db.close()
    return top.merge(coordinates, on=["id_store", "week"], how="left", validate="one_to_one")


def project(frame, land):
    frame = frame.copy()
    valid = frame.lon.between(-180,180) & frame.lat.between(-90,90)
    if not valid.all():
        raise ValueError(f"{(~valid).sum()} forecast rows lack valid coordinates")
    frame["x"], frame["y"] = PROJECT.transform(frame.lon.to_numpy(), frame.lat.to_numpy())
    frame["on_land"] = covers(land, points(frame.lon, frame.lat))
    return frame


def draw_base(ax, paths, extent, label_size=9):
    ax.set_facecolor(WATER)
    ax.add_collection(PatchCollection([PathPatch(p) for p in paths], facecolor=LAND,
                                      edgecolor="#8c9da6", linewidth=.55, zorder=1))
    ax.set(xlim=extent[:2], ylim=extent[2:], aspect="equal", xticks=[], yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#c3cdd2")
        spine.set_linewidth(.7)
    for name,(lon,lat) in BOROUGH_LABELS.items():
        x,y=PROJECT.transform(lon,lat)
        ax.text(x,y,name,ha="center",va="center",fontsize=label_size,fontweight="bold",
                color=INK,zorder=6,bbox=dict(facecolor=WATER,alpha=.88,edgecolor="none",pad=1.6))


def map_tools(ax, extent, compact=False):
    xmin,xmax,ymin,ymax=extent
    width,height=xmax-xmin,ymax-ymin
    x,y=xmin+width*.065,ymin+height*.071
    length=5000
    ax.plot([x,x+length],[y,y],color=INK,lw=1.5,zorder=10,solid_capstyle="butt")
    for pos in (x,x+length):
        ax.plot([pos,pos],[y-280,y+280],color=INK,lw=.8,zorder=10)
    ax.text(x,y+500,"0",ha="center",fontsize=7 if compact else 8,color=INK)
    ax.text(x+length,y+500,"5 km",ha="center",fontsize=7 if compact else 8,color=INK)
    nx=xmin+.92*width
    ny=ymin+.85*height
    ax.annotate("",xy=(nx,ny+.07*height),xytext=(nx,ny),
                arrowprops=dict(arrowstyle="-|>",color=INK,lw=1.3),zorder=10)
    ax.text(nx,ny+.075*height,"GN",ha="center",va="bottom",fontsize=7 if compact else 8,
            color=INK,fontweight="bold")


def title(fig, headline, subtitle):
    fig.text(.052,.952,headline,fontsize=24,fontweight="bold",color=INK,va="top")
    fig.text(.053,.895,subtitle,fontsize=11,color=MUTED,va="top")


def footer(fig, line, page):
    fig.add_artist(Line2D([.053,.947],[.081,.081],transform=fig.transFigure,color="#c5cfd6",lw=.65))
    fig.text(.053,.057,line,fontsize=8,color=MUTED,va="center")
    fig.text(.053,.033,"Sources: Advan Weekly Patterns+ and NYC DCP Borough Boundaries (shoreline-clipped, 26c). "
             "Projection: NAD83 / UTM zone 18N (EPSG:26918). GN = grid north.",fontsize=8,color=MUTED,va="center")
    fig.text(.947,.033,f"{page} / 2",fontsize=8,color=MUTED,ha="right",va="center")


def overview(latest, paths, extent):
    fig=plt.figure(figsize=(14,8.5),facecolor="white")
    start=pd.Timestamp(latest.forecast_start.iloc[0])
    end=pd.Timestamp(latest.forecast_end.iloc[0])
    title(fig,"NYC third-space candidate forecast",
          f"Forecast issued from data through October 25, 2026  |  {start:%b %d, %Y} – {end:%b %d, %Y}")
    ax1=fig.add_axes([.05,.24,.435,.575])
    ax2=fig.add_axes([.515,.24,.435,.575])
    top=latest.nsmallest(100,"rank")
    xy=np.floor(latest[["x","y"]].to_numpy()/1000).astype(int)
    grid=pd.DataFrame(xy,columns=["x","y"]).value_counts()
    color=ListedColormap(PALETTE)
    norm=BoundaryNorm(BINS,len(PALETTE))
    cells=[Rectangle((x*1000,y*1000),1000,1000) for x,y in grid.index]
    for ax in (ax1,ax2):
        draw_base(ax,paths,extent)
        map_tools(ax,extent)
    ax1.add_collection(PatchCollection(cells,cmap=color,norm=norm,array=grid.to_numpy(),
                                       edgecolor="white",linewidth=.18,zorder=2))
    ax2.scatter(top.x,top.y,s=26,color="#75438c",edgecolors="white",linewidth=.42,
                alpha=.92,zorder=4)
    ax1.set_title(f"A  All ranked candidates  ({len(latest):,})",loc="left",fontweight="bold",
                  fontsize=13,color=INK,pad=12)
    ax2.set_title("B  Top 100 ranked candidates",loc="left",fontweight="bold",
                  fontsize=13,color=INK,pad=12)
    for i,(label,c) in enumerate(zip(BIN_LABELS,PALETTE)):
        x=.059+i*.069
        fig.add_artist(Rectangle((x,.185),.025,.018,transform=fig.transFigure,facecolor=c,
                                edgecolor="#81909b",linewidth=.35))
        fig.text(x+.03,.194,label,fontsize=8,color=INK,va="center")
    fig.text(.059,.151,"Ranked POIs per 1 × 1 km cell. Counts reflect Advan coverage.",fontsize=9,color=MUTED)
    fig.text(.53,.194,"●  One top-ranked POI",fontsize=10,color="#75438c",va="center")
    counts=top.groupby("borough").size()
    summary="  ·  ".join(f"{b}: {counts.get(b,0)}" for b in
                        ["Bronx","Brooklyn","Manhattan","Queens","Staten Island"])
    fig.text(.53,.151,summary,fontsize=8.8,color=MUTED)
    footer(fig,"The map shows candidates for sustained dwell and multi-day visitation. "
           "Social use has not been independently assessed.",1)
    assert grid.sum()==len(latest) and len(top)==100
    return fig


def holdout_maps(holdout, paths, extent):
    fig=plt.figure(figsize=(14,8.5),facecolor="white")
    title(fig,"Where the 2026 holdout forecasts matched",
          "Four 13-week evaluations  |  The top 100 ranked places at each forecast start")
    positions=[[.13,.486,.34,.322],[.54,.486,.34,.322],[.13,.12,.34,.322],[.54,.12,.34,.322]]
    for index,((start,group),pos) in enumerate(zip(holdout.groupby("forecast_start"),positions)):
        ax=fig.add_axes(pos)
        draw_base(ax,paths,extent,label_size=6.4)
        map_tools(ax,extent,compact=True)
        for status in ("below_threshold","insufficient_data","hit"):
            items=group[group.outcome.eq(status)]
            _,color,marker,size=OUTCOMES[status]
            options=dict(edgecolors="white",linewidth=.35) if marker=="o" else dict(linewidth=1.1)
            ax.scatter(items.x,items.y,c=color,marker=marker,s=size,zorder=4,**options)
        end=group.forecast_end.iloc[0]
        hits=group.outcome.eq("hit").sum()
        unknown=group.outcome.eq("insufficient_data").sum()
        ax.set_title(f"{chr(65+index)}  {start:%b %d} – {end:%b %d}   |   {hits} hits, {unknown} unknown",
                     fontsize=9.5,color=INK,pad=6,fontweight="bold")
    handles=[Line2D([],[],marker=m,markersize=6,linestyle="",color=c,label=l)
             for l,c,m,_ in OUTCOMES.values()]
    fig.legend(handles=handles,loc="upper center",bbox_to_anchor=(.5,.876),ncol=3,
               frameon=False,fontsize=9,labelcolor=INK)
    footer(fig,"Hits satisfy the Advan behavior threshold. The July windows overlap, and a location can appear in more than one panel.",2)
    return fig


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=ROOT/"outputs/advan_forecast")
    parser.add_argument("--cache",type=Path,default=ROOT/"data/advan_forecast/weekly_features.parquet")
    parser.add_argument("--boundaries",type=Path,default=ROOT/"data/advan_forecast/nyc_boroughs.geojson")
    args=parser.parse_args()
    geoms=get_boundaries(args.boundaries)
    paths=polygon_patches(geoms)
    land=union_all(geoms)
    latest=project(pd.read_csv(args.results/"latest_candidate_ranking.csv",dtype={"id_store":str}),land)
    holdout=project(read_holdout(args.results,args.cache),land)
    if holdout.forecast_start.nunique()!=4 or not holdout.groupby("forecast_start").size().eq(100).all():
        raise ValueError("Expected four 2026 holdout rankings of 100 POIs each")
    xs,ys=np.vstack([p.vertices for p in paths]).T
    extent=(xs.min()-2000,xs.max()+2000,ys.min()-2600,ys.max()+2600)
    for frame in (latest,holdout):
        inside=frame.x.between(*extent[:2]) & frame.y.between(*extent[2:])
        if not inside.all():
            raise ValueError(f"{(~inside).sum()} POIs lie outside the map extent. Review their coordinates.")
    charts=[overview(latest,paths,extent),holdout_maps(holdout,paths,extent)]
    with PdfPages(args.results/"2026_spatial_results.pdf") as pdf:
        for fig,stem in zip(charts,("2026_forecast_distribution","2026_holdout_distribution")):
            pdf.savefig(fig,facecolor="white")
            fig.savefig(args.results/f"{stem}.png",dpi=300,facecolor="white")
            plt.close(fig)
    print(f"Mapped {len(latest):,} candidates and {len(holdout)} holdout entries.")
    print(f"Off shoreline-clipped land: {(~latest.on_land).sum()} candidates, "
          f"{(~holdout.on_land).sum()} holdout entries. Coordinates shown as recorded.")

if __name__=="__main__":
    main()

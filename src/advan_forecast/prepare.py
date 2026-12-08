"""Prepare NYC weekly Advan features. Run from the workspace or pass paths."""
from pathlib import Path
import argparse
import re
import duckdb
import pandas as pd

WORKSPACE = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = WORKSPACE / "data" / "advan_forecast" / "weekly_features.parquet"

BOROUGHS = {'36005':'Bronx','36047':'Brooklyn','36061':'Manhattan',
            '36081':'Queens','36085':'Staten Island'}
CATEGORIES = {
    '722515':'Snack and beverage shops','519120':'Libraries and archives',
    '712190':'Nature parks and similar places','712110':'Museums',
    '713940':'Fitness and recreation centers','813410':'Civic and social organizations',
    '722511':'Full-service restaurants','722513':'Limited-service restaurants',
    '722410':'Bars and drinking places','451211':'Bookstores',
    '812111':'Barber shops','812112':'Beauty salons','711110':'Theater companies',
    '711130':'Musical groups and artists',
}

def prepare(root: Path, cache: Path):
    eligible = []
    for file in root.glob('*.parquet'):
        match = re.match(r'^(\d{4}-\d{2}-\d{2})--', file.name)
        if match and '2021-01-04' <= match[1] <= '2026-10-19':
            eligible.append((match[1],file))
    eligible.sort()
    expected = pd.date_range('2021-01-04','2026-10-19',freq='W-MON').strftime('%Y-%m-%d')
    if [date for date,_ in eligible] != list(expected):
        raise ValueError('Expected exactly one file for each required Monday')
    cache.parent.mkdir(parents=True,exist_ok=True)
    tmp = cache.with_suffix('.partial.parquet')
    con = duckdb.connect()
    con.execute("SET threads = 5")
    con.read_parquet([str(file) for _,file in eligible],union_by_name=True).create_view('source')
    con.execute(f"""
    COPY (
      WITH base AS (
        SELECT cast(id_store AS VARCHAR) AS id_store, date_range_start::DATE AS week,
          trim(naics_code) AS naics, left(poi_cbg,5) AS county,
          latitude::DOUBLE AS lat,longitude::DOUBLE AS lon,
          location_name AS name,street_address AS address,
          visit_counts::DOUBLE AS visits,visitor_counts::DOUBLE AS visitors,
          try_cast(bucketed_dwell_times AS JSON) AS bins,
          try_cast(visits_by_day AS JSON) AS days
        FROM source
        WHERE left(poi_cbg,5) IN ({','.join(repr(x) for x in BOROUGHS)})
          AND trim(naics_code) IN ({','.join(repr(x) for x in CATEGORIES)})
      ), parts AS (
        SELECT * EXCLUDE(bins,days),
          try_cast(json_extract(bins,'$."<5"') AS DOUBLE) AS short,
          try_cast(json_extract(bins,'$."5-20"') AS DOUBLE) AS quick,
          try_cast(json_extract(bins,'$."21-60"') AS DOUBLE) AS middle,
          try_cast(json_extract(bins,'$."61-240"') AS DOUBLE) AS long,
          try_cast(json_extract(bins,'$.">240"') AS DOUBLE) AS very_long,
          CASE WHEN json_array_length(days)=7 THEN
            try_cast(json_extract(days,'$[5]') AS DOUBLE)
            + try_cast(json_extract(days,'$[6]') AS DOUBLE) END AS weekend_count,
          CASE WHEN json_array_length(days)=7 THEN
            list_sum(try_cast(days AS DOUBLE[])) END AS daily_total
        FROM base
      )
      SELECT id_store,week,naics,county,lat,lon,name,address,visits,visitors,
        CASE WHEN least(short,quick,middle,long,very_long)>=0
          THEN middle/nullif(short+quick+middle+long+very_long,0) END AS dwell,
        CASE WHEN least(short,quick,middle,long,very_long)>=0
          THEN (middle+long)/nullif(short+quick+middle+long+very_long,0) END AS alt_dwell,
        CASE WHEN visitors>0 AND visits>=visitors THEN visits/visitors END AS frequency,
        CASE WHEN weekend_count BETWEEN 0 AND daily_total
          THEN weekend_count/nullif(daily_total,0) END AS weekend
      FROM parts
    ) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)
    """, [str(tmp)])
    con.read_parquet(str(tmp)).create_view('cached')
    n, keys, weeks, first, last, empty_ids = con.execute("""
      SELECT count(*),count(distinct (id_store,week)),count(distinct week),min(week),max(week),
        count(*) FILTER (WHERE id_store IS NULL)
      FROM cached
    """).fetchone()
    if n!=keys or weeks!=len(expected) or str(first)!=expected[0] or str(last)!=expected[-1] or empty_ids:
        raise ValueError(f'Unexpected POI-week coverage or key duplicates: {(n,keys,weeks,first,last,empty_ids)}')
    con.close()
    tmp.replace(cache)
    print(f'Prepared {n:,} candidate POI-weeks in {weeks} weeks. {first} to {last}.',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,required=True,help='Directory of weekly Advan Parquet files')
    parser.add_argument('--cache',type=Path,default=DEFAULT_CACHE)
    args=parser.parse_args()
    prepare(args.source,args.cache)

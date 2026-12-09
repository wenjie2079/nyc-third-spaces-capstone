"""Identify candidates from observed Advan behavior across the complete weeks of a year."""

import argparse
from pathlib import Path

import duckdb
import pandas as pd

from prepare import DEFAULT_CACHE, WORKSPACE


def summarize(cache: Path, out: Path, year: int):
    with duckdb.connect() as db:
        db.read_parquet(str(cache)).create_view("weekly")
        weeks = pd.DatetimeIndex(db.execute(
            "SELECT DISTINCT week FROM weekly WHERE year(week) = ? AND year(week + 6) = ? ORDER BY week",
            [year, year],
        ).fetchnumpy()["week"])
        if weeks.empty or not weeks.equals(pd.date_range(f"{year}-01-01", weeks[-1], freq="W-MON")):
            raise ValueError(f"Expected consecutive complete weekly records from the first Monday of {year}")
        start, end = weeks[0].date(), (weeks[-1] + pd.Timedelta(days=6)).date()
        minimum_weeks = (3 * len(weeks) + 3) // 4
        result = db.execute("""
            WITH period AS (
                SELECT * FROM weekly WHERE week BETWEEN $start AND $last_week
            ), location AS (
                SELECT id_store, naics, county, lat, lon
                FROM period
                QUALIFY row_number() OVER (PARTITION BY id_store ORDER BY week DESC) = 1
            ), valid AS (
                SELECT p.*
                FROM period p JOIN location l USING (id_store, naics)
                WHERE isfinite(p.dwell) AND isfinite(p.frequency)
            ), ranked AS (
                SELECT id_store, dwell, frequency, visits,
                    count(*) OVER category AS reference_size,
                    rank() OVER (category ORDER BY dwell) - 1
                        + 0.5 * count(*) OVER (PARTITION BY naics, dwell) AS dwell_rank,
                    rank() OVER (category ORDER BY frequency) - 1
                        + 0.5 * count(*) OVER (PARTITION BY naics, frequency) AS frequency_rank
                FROM valid
                WINDOW category AS (PARTITION BY naics)
            ), evidence AS (
                SELECT id_store, count(*) AS valid_weeks,
                    count(*) FILTER (WHERE dwell_rank + frequency_rank >= 1.5 * reference_size
                        AND least(dwell_rank, frequency_rank) >= 0.5 * reference_size) AS high_weeks,
                    median(dwell) AS median_dwell_share,
                    median(frequency) AS median_weekly_visits_per_visitor
                FROM ranked
                WHERE reference_size >= 30
                GROUP BY id_store
            )
            SELECT l.*, $start AS observed_start, $end AS observed_end,
                $weeks AS available_weeks, coalesce(e.valid_weeks, 0) AS valid_weeks,
                coalesce(e.high_weeks, 0) AS high_weeks, e.median_dwell_share,
                e.median_weekly_visits_per_visitor,
                coalesce(e.valid_weeks >= $min_weeks, false) AS sufficient_observations,
                coalesce(e.valid_weeks >= $min_weeks AND 3 * e.high_weeks >= 2 * e.valid_weeks,
                         false) AS observed_candidate
            FROM location l LEFT JOIN evidence e USING (id_store)
            ORDER BY id_store
        """, {"start": start, "end": end, "last_week": weeks[-1].date(),
              "weeks": len(weeks), "min_weeks": minimum_weeks}).df()

    out.mkdir(parents=True, exist_ok=True)
    output = out / f"{year}_observed_candidates.csv"
    result.to_csv(output, index=False)
    print(f"{start} to {end}: {len(weeks)} complete weeks, {len(result):,} POIs, "
          f"{result.sufficient_observations.sum():,} with at least {minimum_weeks} valid weeks, "
          f"{result.observed_candidate.sum():,} candidates.")
    print(result.groupby("county")["observed_candidate"].sum().to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--out", type=Path, default=WORKSPACE / "outputs" / "advan_forecast")
    parser.add_argument("--year", type=int, default=2026)
    args = parser.parse_args()
    summarize(args.cache, args.out, args.year)

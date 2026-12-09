"""Summarize observed candidate behavior and 13-week transitions by Advan category."""

import argparse
import json
from pathlib import Path

from catboost import CatBoostClassifier
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss

from prepare import CATEGORIES, DEFAULT_CACHE, WORKSPACE
from run_experiment import H, K, WeeklyPanel, model_inputs, ranked


def score_snapshot(panel, model, start, label=True):
    frame = panel.snapshot(start, label=label)
    frame["score"] = model.predict_proba(model_inputs(frame))[:, 1]
    return frame


def log_odds(scores):
    scores = np.clip(np.asarray(scores), 1e-6, 1 - 1e-6)
    return np.log(scores / (1 - scores)).reshape(-1, 1)


def summarize(cache: Path, out: Path):
    protocol = json.loads((out / "frozen_protocol.json").read_text(encoding="utf-8"))
    if protocol["forecast_weeks"] != H or not protocol["frozen_method"].startswith("catboost_"):
        raise ValueError("Expected the frozen 13-week CatBoost protocol")

    panel = WeeklyPanel(cache)
    model = CatBoostClassifier()
    model.load_model(str(out / "selected_catboost.cbm"))
    forecast_start = panel.weeks[-1] + pd.Timedelta(weeks=1)
    recent_start = forecast_start - pd.Timedelta(weeks=H)

    calibration = pd.concat([
        score_snapshot(panel, model, start).dropna(subset=["target"])
        for start in protocol["validation_starts"]
    ], ignore_index=True)
    calibrator = LogisticRegression().fit(log_odds(calibration.score), calibration.target)
    if calibrator.coef_[0, 0] <= 0:
        raise ValueError("Calibration must preserve the model's ranking direction")

    recent = None
    for origin in protocol["test_starts"]:
        window = score_snapshot(panel, model, origin)
        evaluable = window.dropna(subset=["target"])
        calibrated = calibrator.predict_proba(log_odds(evaluable.score))[:, 1]
        print(f"Holdout {origin}: actual {evaluable.target.mean():.2%}, "
              f"calibrated {calibrated.mean():.2%}, "
              f"Brier {brier_score_loss(evaluable.target, evaluable.score):.4f} raw / "
              f"{brier_score_loss(evaluable.target, calibrated):.4f} calibrated")
        if pd.Timestamp(origin) == recent_start:
            recent = window
    if recent is None:
        recent = score_snapshot(panel, model, recent_start)
    forecast = ranked(score_snapshot(panel, model, forecast_start, label=False), "score")
    forecast["probability"] = calibrator.predict_proba(log_odds(forecast.score))[:, 1]

    observed = pd.read_csv(out / f"{forecast_start.year}_observed_candidates.csv",
                           dtype={"naics": str}, parse_dates=["observed_start", "observed_end"])
    if not observed.observed_end.eq(forecast_start - pd.Timedelta(days=1)).all():
        raise ValueError("Observed candidates and the forecast must share the same data cutoff")
    observed["category"] = observed.naics.map(CATEGORIES)
    if observed.category.isna().any():
        raise ValueError("Unrecognized observed candidate category")
    summary = observed.groupby("category").agg(
        observed_pois=("category", "size"),
        observed_evaluable=("sufficient_observations", "sum"),
        observed_candidates=("observed_candidate", "sum"),
    )
    indicators = observed.loc[observed.sufficient_observations].groupby("category").agg(
        median_21_to_60_minute_share=("median_dwell_share", "median"),
        median_weekly_visits_per_visitor=("median_weekly_visits_per_visitor", "median"),
    )
    recent_summary = recent.groupby("category", observed=True).agg(
        recent_eligible=("category", "size"),
        recent_evaluable=("target", "count"),
        recent_hits=("target", "sum"),
    )
    forecast_summary = forecast.groupby("category", observed=True).agg(
        forecast_eligible=("category", "size"),
        forecast_transition_rate=("probability", "mean"),
        forecast_expected_hits_if_all_evaluable=("probability", "sum"),
    )
    forecast_summary["forecast_top_100"] = forecast.head(K).category.value_counts()
    summary = summary.join([indicators, recent_summary, forecast_summary])
    count_columns = ["recent_eligible", "recent_evaluable", "recent_hits", "forecast_eligible",
                     "forecast_top_100"]
    summary[count_columns] = summary[count_columns].fillna(0).astype(int)
    summary["observed_candidate_rate"] = (
        summary.observed_candidates / summary.observed_evaluable.replace(0, np.nan))
    summary["recent_transition_rate"] = (
        summary.recent_hits / summary.recent_evaluable.replace(0, np.nan))
    summary["forecast_change_pp"] = 100 * (
        summary.forecast_transition_rate - summary.recent_transition_rate)
    summary["observed_start"] = observed.observed_start.iloc[0].date()
    summary["observed_end"] = observed.observed_end.iloc[0].date()
    summary["recent_start"] = recent_start.date()
    summary["recent_end"] = (forecast_start - pd.Timedelta(days=1)).date()
    summary["forecast_start"] = forecast_start.date()
    summary["forecast_end"] = (forecast_start + pd.Timedelta(weeks=H, days=-1)).date()
    output = out / f"{forecast_start.year}_category_performance.csv"
    summary.sort_values("observed_candidates", ascending=False).to_csv(
        output, float_format="%.8f", encoding="utf-8-sig")
    print(f"Wrote {len(summary)} POI categories to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--out", type=Path, default=WORKSPACE / "outputs" / "advan_forecast")
    args = parser.parse_args()
    summarize(args.cache, args.out)

"""Plot the observed and forecast rates for each evaluated POI category."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator, PercentFormatter
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "outputs" / "advan_forecast"
RATE_COLUMNS = ["observed_candidate_rate", "recent_transition_rate", "forecast_transition_rate"]
INK = "#30243c"
OBSERVED = "#342044"
FORECAST = "#502675"
BAR_FILL = "#5d3b80"


def plot_rates(data):
    data = data.sort_values(["observed_candidate_rate", "category"], ascending=[False, True])
    rows = np.arange(len(data))
    observed, recent, forecast = (100 * data[column].to_numpy() for column in RATE_COLUMNS)

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "DejaVu Sans"],
        "font.size": 7,
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "text.color": INK,
        "axes.labelcolor": INK,
        "axes.edgecolor": "#81768f",
        "axes.linewidth": .55,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "xtick.color": INK,
        "ytick.color": INK,
        "legend.frameon": False,
    })
    fig, (left, right) = plt.subplots(1, 2, figsize=(183 / 25.4, 109 / 25.4),
                                     gridspec_kw={"width_ratios": [1, 1.18]}, sharey=True)
    fig.subplots_adjust(left=.25, right=.98, top=.86, bottom=.23, wspace=.18)

    for ax, title, limit, interval in [
        (left, "2026 observed candidates", max(20, 5 * np.ceil(observed.max() / 5)), 5),
        (right, "13-week transition", max(5, np.ceil(max(recent.max(), forecast.max()))), 1),
    ]:
        ax.set_title(title, loc="left", fontsize=8.5, fontweight="bold", pad=9)
        ax.set_xlim(0, limit)
        ax.xaxis.set_major_locator(MultipleLocator(interval))
        ax.xaxis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
        ax.tick_params(axis="x", length=2.5, width=.55, pad=3)
        ax.tick_params(axis="y", length=0, pad=5)
        ax.set_axisbelow(True)
        ax.grid(axis="x", color="#e6dfee", linewidth=.45)
        ax.grid(axis="y", color="#f1edf5", linewidth=.40)

    left.set_yticks(rows, labels=data.category)
    left.set_ylim(len(rows) - .45, -.55)
    right.tick_params(axis="y", labelleft=False)
    left.set_xlabel("Share meeting sustained-behavior criteria")
    right.set_xlabel("Transition rate")

    left.barh(rows, observed, height=.53, color=BAR_FILL, zorder=3)
    left.scatter(observed[observed == 0], rows[observed == 0], marker="|", s=25,
                 color=OBSERVED, linewidths=1.0, clip_on=False, zorder=4)
    right.hlines(rows, np.minimum(recent, forecast), np.maximum(recent, forecast),
                 color="#baaccb", linewidth=1, zorder=2)
    actual_points = right.scatter(recent, rows, s=19, facecolor="white", edgecolor=OBSERVED,
                                  linewidth=.85, clip_on=False, zorder=4)
    forecast_points = right.scatter(forecast, rows, s=18, marker="D", color=FORECAST,
                                    linewidth=0, zorder=3)
    right.legend([actual_points, forecast_points],
                 ["Observed (Jul–Oct 2026)", "CatBoost forecast (Oct 2026–Jan 2027)"],
                 bbox_to_anchor=(0, -.20), loc="upper left", borderaxespad=0,
                 fontsize=6.5, handletextpad=.45, labelspacing=.55)
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=RESULTS / "2026_category_performance.csv")
    parser.add_argument("--output", type=Path, default=RESULTS / "2026_category_performance_figure",
                        help="Output filename without an extension")
    args = parser.parse_args()
    data = pd.read_csv(args.input)
    data = data.loc[data.category.ne("Civic and social organizations")]
    rates = data[RATE_COLUMNS].to_numpy()
    if data.empty or data.category.duplicated().any() or not ((rates >= 0) & (rates <= 1)).all():
        raise ValueError("Expected a single row of valid proportions for each POI category")
    fig = plot_rates(data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for extension in (".pdf", ".svg", ".png"):
        fig.savefig(args.output.with_suffix(extension), dpi=600, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()

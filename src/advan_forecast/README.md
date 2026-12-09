# NYC Third Space Candidate Forecast

The target is a sustained future visitation pattern in Advan Weekly Patterns+, among observed New York City places in the candidate categories. This experiment does not measure trip purpose, individual return rates, social interaction, or whether people consider a venue a third space.

## Results

The 303 weekly files yielded 11,322,484 candidate POI-week records covering 39,004 unique IDs. The 2025 validation selected the depth-six CatBoost model using development origins from July 2023 onward, with a mean of 61.5 known hits per top 100.

| 2026 forecast window | Hits | Below threshold | Insufficient follow-up |
|---|---:|---:|---:|
| Jan 5 to Apr 5 | 70 | 30 | 0 |
| Apr 6 to Jul 5 | 66 | 33 | 1 |
| Jul 6 to Oct 4 | 57 | 41 | 2 |
| Jul 27 to Oct 25 | 48 | 50 | 2 |

The selected model averaged 60.25 known hits per 100, compared with 29.75 for recent behavior score, 17.25 for recent growth and 3.25 for raw foot traffic. The full-history depth-six model averaged 61.5 on the same test windows. The protocol retained the 2025 winner. Both July forecasts share part of their follow-up period.

The forecast based on October 25, 2026 contains 20,937 ranked POIs. Of the top 100, 64 also met the eligibility rule using the 21–240 minute sensitivity check. The ranking retains provider labels. Review generic names and category assignments before interpreting individual sites. All results use the downloaded data release, so historical estimates may reflect vendor backfills.

## Reproduce

Use Python 3.12 and run these commands from the repository root. Set the source path to your authorized local copy of the Advan archive. The cache and output directory default to `data/advan_forecast/` and `outputs/advan_forecast/`, both ignored by Git.

```sh
python -m pip install -r src/advan_forecast/requirements.txt
python src/advan_forecast/prepare.py --source "/path/to/weekly-parquet-files"
python src/advan_forecast/run_experiment.py
```

Use `--cache` on both scripts to share a different cache path. Use `--out` to write the experiment to another directory. Keep raw inputs and venue-level results in approved locations.

## Make the report maps

```sh
python -m pip install matplotlib pyproj "shapely>=2" "pyshp>=2.3"
python src/advan_forecast/plot_spatial_results.py
```

The map uses `latest_candidate_ranking.csv`. This run used observations through October 25, 2026 for a forecast window of October 26, 2026 to January 24, 2027. The PDF and two 300 dpi PNGs are written to the local results directory. Both pages use NAD83 / UTM zone 18N (EPSG:26918), grid north, and the same geographic extent.

- The citywide page shows the count of eligible POIs per 1 × 1 km cell and the individual locations of the top 100 candidates.
- The block-group page assigns each POI to its containing 2020 Census block group using the vendor coordinates. Circle area is proportional to the candidate count. Density divides that count by the Census Bureau's land area (`ALAND`), in square kilometers. Block groups with zero land area are omitted from both panels on this page. Their candidates appear in the citywide distribution.

Counts and densities reflect the provider's coverage and the model's eligibility rules. The first run caches the [NYC DCP shoreline-clipped borough boundaries](https://data.cityofnewyork.us/City-Government/Borough-Boundaries/gthc-hcne/data) and the [2020 Census TIGER/Line block group shapefile](https://www.census.gov/cgi-bin/geo/shapefiles/index.php?layergroup=Block+Groups&year=2020) for New York. The block group polygons are clipped to the borough shorelines for display. Use `--boundaries` or `--block-groups` to supply local copies.

To generate a single choropleth as a PDF and a 300 dpi PNG:

```sh
python src/advan_forecast/plot_spatial_results.py --cbg-per-capita
```

The rate divides the number of ranked candidate POIs in each block group by its 2020 resident population and multiplies by 1,000. Population comes from `POP100` in the [New York 2020 Census PL 94-171 geographic header](https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/New_York/) and is joined by 12-digit block group GEOID. Block groups with land and zero residents are hatched because their rate is undefined. The rate describes candidate locations relative to the local residential population. Use `--population` to provide a local copy of the public ZIP.

Only the source Parquet files dated January 4, 2021 to October 19, 2026 are read. The October 19 file contains the week ending October 25. Preparation subsets the five boroughs by POI CBG prefix and the same candidate-category list used in the 2020 pilot. Rows lacking a usable NYC CBG are excluded. It checks the one-file-per-week pattern, weekly coverage, and POI-week uniqueness. It leaves the source unchanged.

## Outcome

For each forecast start, the preceding 52 weeks define the empirical percentiles of two features within each venue category. Dwell share is the 21–60 minute count divided by the sum of the five supplied dwell buckets. Visits divided by weekly visitors is the mean visit-days proxy. The mean percentile must be at least 75 and each percentile at least 50 for a high week. The percentiles are frozen separately at each forecast origin.

The ranking universe consists of POIs with a record at the latest available week, at least 10 valid weeks in the prior 13, and strictly fewer than one third high weeks. The outcome is positive if at least two thirds of the following valid weeks are high, with at least 10 valid future weeks. Invalid or missing observations are unknown. Observations must match the POI's category at the forecast origin.

## Model selection and evaluation

The 2021 data supply the initial 52-week history. Development origins start January 3, 2022, are spaced four weeks apart, and have complete outcomes ending by December 29, 2024. Two alternative training histories are compared, using all development origins or only those starting July 3, 2023 or later. For each version, CatBoost depth 4 or 6 is evaluated with 275 iterations and a learning rate of 0.08. Training uses lagged summaries, trends, seasonality, category and borough. IDs and names are used for alignment or output only.

The comparison includes recent behavior score, recent behavior growth and recent traffic volume. All methods use the same eligible places. Candidates are sorted before any application of future coverage criteria. Model selection uses mean known hits in the top 100 across the four 2025 origins, with mean average precision among outcomes that can be observed as the tie-break. The selection is written before 2026 evaluation. The 2026 table includes other models for comparison, and does not change the 2025 selection. Models trained on the development set are held fixed through 2025 and 2026. A prediction's reference percentiles and features use the data available before that prediction. Nearby origins overlap and cannot be treated as independent replications.

The latest map uses data through October 25, 2026 for a forecast covering October 26, 2026 to January 24, 2027. This window has no complete observed outcome in the archive. The alternative dwell flag shows whether a POI remains eligible if the dwell feature is expanded to 21–240 minutes. It does not indicate that the alternate model gives the same rank.

## Output fields

- 2025_model_selection.csv and 2026_holdout_metrics.csv contain one row per method and date. Known hit rate divides confirmed hits by the full top 100. Hit rate observed divides by top 100 candidates with sufficient follow-up.
- 2026_holdout_top100.csv lists the selected model's top 100 at each test origin with observed outcome and week counts.
- 2026_holdout_subgroups.csv summarizes those rows by borough and Advan category.
- latest_candidate_ranking.csv lists all eligible locations for the latest forecast. ranking_score is on the selected method's original scale and should be interpreted as a ranking signal.
- latest_candidate_map.html shows the top 100 with place and category information. Street basemap tiles require internet access.
- frozen_protocol.json records the model selected using 2025 and the outcome definition.
- selected_catboost.cbm contains the frozen model.

## Method references

- [Borsellino, Charles-Edwards, and Corcoran (2021), A Toolkit for Measuring Visitation in Third Places](https://doi.org/10.1007/s12061-020-09372-1) motivates dwell and visitation measures.
- [Finlay et al. (2026), Measuring “third places”](https://doi.org/10.1002/alz.71412) discusses Advan NAICS categories and the limits of attributing social function from business listings.
- [Hyndman and Athanasopoulos, Forecasting: Principles and Practice](https://otexts.com/fpp3/tscv.html) describes evaluation with a rolling forecast origin. The 13-week horizon and thresholds are project definitions.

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

Only the source Parquet files dated January 4, 2021 to October 19, 2026 are read. The October 19 file contains the week ending October 25. Preparation subsets the five boroughs by POI CBG prefix and the same candidate-category list used in the 2020 pilot. Rows lacking a usable NYC CBG are excluded. It checks the one-file-per-week pattern, weekly coverage, and POI-week uniqueness. It leaves the source unchanged.

## Observed and forecast maps

```sh
python -m pip install matplotlib pyproj "shapely>=2" "pyshp>=2.3"
python src/advan_forecast/observed_candidates.py
python src/advan_forecast/plot_spatial_results.py
```

### Observed third-space candidates, January 5 to October 25, 2026

The 2026 calculation uses the 42 complete weeks from January 5 to October 25 in the archived Advan release. January 1 to 4 belong to a cross-year week and are excluded because weekly dwell and unique visitor counts cannot be split by day. The analysis covers 38,336 distinct POIs in the candidate categories. Of these, 27,226 have sufficient observations and 3,280 meet the sustained behavior rule.

For each POI, use the category and coordinates from its last observed week. Score only weeks in that category with both a valid 21–60 minute dwell share and a valid visits-per-visitor ratio. Calculate midrank percentiles over the observed 2026 POI-weeks within each category. The average of the two percentiles must reach 75 and each must reach 50 for a high week. A candidate needs valid observations in at least three quarters of the available weeks (32 of 42 in this release), with at least two thirds of its valid weeks classified as high. This is a descriptive proxy based on aggregate visits and dwell behavior.

The map reads `2026_observed_candidates.csv`. Each POI is assigned to its containing 2020 Census block group. For block groups with at least 1,000 residents, the rate divides the number of observed candidates by the 2020 resident population and multiplies by 10,000. Light gray identifies excluded block groups, which contain 859 of the 3,280 candidates in this release.

Population comes from `POP100` in the [New York 2020 Census PL 94-171 geographic header](https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/New_York/). The map uses [2020 Census TIGER/Line block groups](https://www.census.gov/cgi-bin/geo/shapefiles/index.php?layergroup=Block+Groups&year=2020) clipped for display to the [NYC DCP borough shorelines](https://data.cityofnewyork.us/City-Government/Borough-Boundaries/gthc-hcne/data), in NAD83 / UTM zone 18N (EPSG:26918). The first run caches these public inputs. Pass `--population`, `--block-groups`, or `--boundaries` to use local copies.

The map uses five classes per 10,000 residents (0 through 1, above 1 to below 5, 5 to below 10, 10 to below 20, and 20 or more). Rates are calculated before classification without rounding.

### CatBoost forecast, October 26, 2026 to January 24, 2027

The forecast map reads `latest_candidate_ranking.csv` and checks the selected method in `frozen_protocol.json`. It marks the 100 highest-ranked POIs from 20,937 eligible locations. Dark blue shows citywide ranks 1 to 25 and light blue shows ranks 26 to 100.

Each map is exported as a single-page PDF and a 300 dpi PNG. Both use the same citywide extent and the same Midtown through Lower Manhattan inset, with a scale bar for each view.

## How the CatBoost forecast works

**1. Build a weekly behavior score.** The input covers New York City POIs in the project’s candidate NAICS categories. The two weekly indicators are the share of visits lasting 21 to 60 minutes (out of the five reported dwell buckets) and weekly visits divided by weekly unique visitors. The ratio measures average visit frequency within a week. Individual return visits across weeks are unavailable. A valid week has both indicators and matches the POI's NAICS category at the forecast origin.

At each forecast origin, transform each indicator to a midrank percentile against valid POI-week observations in the same NAICS category during the preceding 52 weeks. The reference includes POIs present in the last pre-forecast week and requires at least 30 valid POI-weeks per category. A week qualifies as high if each percentile is at least 50 and their mean is at least 75. Keep this reference fixed when evaluating the 13-week outcome.

**2. Screen for locations eligible for a transition.** A POI needs a record in the latest pre-forecast week, at least 10 valid weeks in the preceding 13, and high weeks in strictly fewer than one third of those valid weeks. These criteria focus the forecast on locations whose recent behavior leaves room for a sustained increase.

**3. Define the training label.** Examine the 13 weeks beginning on the forecast start date. With at least 10 valid follow-up weeks, assign a positive label if at least two thirds of those weeks qualify as high. Assign a negative label if observable follow-up falls below that fraction. Treat locations with fewer than 10 valid follow-up weeks as unknown and exclude them from training.

**4. Fit and rank.** CatBoost uses recent behavior level, change, high-week share and observation coverage, plus lagged summaries of dwell, visit frequency, visits, visitors and weekend share. The inputs also include calendar seasonality, NAICS category and borough. At the latest forecast origin, sort eligible POIs by the selected model's positive-class score in descending order and break ties by POI ID. The score ranks the chance of meeting the Advan proxy. Survey responses are needed to assess whether residents use these places for social connection, relaxation or community activities.

## Model selection and evaluation

The 2021 data supply the initial 52-week history. Development origins start January 3, 2022, are spaced four weeks apart, and have complete outcomes ending by December 29, 2024. Two alternative training histories are compared, using all development origins or only those starting July 3, 2023 or later. For each version, CatBoost depth 4 or 6 is evaluated with 275 iterations and a learning rate of 0.08. Training uses lagged summaries, trends, seasonality, category and borough. IDs and names are used for alignment or output only.

The comparison includes recent behavior score, recent behavior growth and recent traffic volume. All methods use the same eligible places. Candidates are sorted before any application of future coverage criteria. Model selection uses mean known hits in the top 100 across the four 2025 origins, with mean average precision among outcomes that can be observed as the tie-break. The selection is written before 2026 evaluation. The 2026 table includes other models for comparison, and does not change the 2025 selection. Models trained on the development set are held fixed through 2025 and 2026. A prediction's reference percentiles and features use the data available before that prediction. Nearby origins overlap and cannot be treated as independent replications.

The forecast ranking uses data through October 25, 2026 for a forecast covering October 26, 2026 to January 24, 2027. This window has no complete observed outcome in the archive. The alternative dwell flag shows whether a POI remains eligible if the dwell feature is expanded to 21–240 minutes.

## 2026 performance by POI category

Run the category summary after generating the observed candidates and saving the frozen CatBoost model.

```sh
python src/advan_forecast/category_performance.py
python src/advan_forecast/plot_category_performance.py
```

The summary reports counts and shares for the 12 categories observed in this release. The year-to-date share uses the number of 2026 POIs with at least 32 valid weeks as the denominator and the number that meet the sustained behavior rule as the numerator. It also reports category medians of the POI-level dwell share and weekly visits-per-visitor medians among these evaluable locations.

The 13-week comparison uses the forecast transition rule. For July 27 to October 25, 2026, calculate the observed hit rate among eligible POIs with at least 10 valid follow-up weeks. For October 26, 2026 to January 24, 2027, estimate the transition rate among eligible POIs by averaging their calibrated CatBoost scores. The calibration is a single logistic regression on the log-odds of the frozen model's raw scores, fit to evaluable POI forecasts from the four 2025 model-selection windows. The four 2026 holdouts provide an out-of-time check. The calibration is pooled across categories and leaves the original rank order intact.

The percentage-point change subtracts the latest observed 13-week transition rate from the next 13-week forecast rate. The qualifying POIs can differ between windows. The expected count sums calibrated scores and assumes the full eligible group can be evaluated, so incomplete follow-up can lower the confirmed count. These estimates cover transitions among eligible POIs and provide no estimate of the net change in all existing third spaces or total visits. The table reports sample sizes because categories with few observations or hits can produce unstable estimates. The two categories in the input list with no observed records in this release (theater companies and musical groups and artists) are omitted.

The two-panel figure uses the same category order in both panels. The left panel shows observed candidate shares and the right panel compares observed and forecast 13-week transition rates. Points and bars are descriptive estimates. Both panels omit civic and social organizations because each comparison group contains only one location. The category CSV retains that category and the denominators for all estimates. The figure exports to PDF, SVG, and 600 dpi PNG.

## School-to-candidate walking network

After generating the observed candidates, build the 15-minute bipartite network:

```sh
python -m pip install networkx osmium pyproj "shapely>=2.1" pyshp
python src/advan_forecast/school_walk_network.py
```

The two node sets are school records in the [NYC DOE School Point Locations](https://data.cityofnewyork.us/Education/School-Point-Locations/jfju-ynrr) August 2024 layer and all POIs that met the 2026 observed behavior rule. School records retain ATS identifiers and building codes for identifying co-located schools. The block-group population threshold applies to the rate map only.

The street graph uses the [BBBike NYC extract of OpenStreetMap](https://download.bbbike.org/osm/bbbike/NewYork/). It includes public pedestrian paths and streets that permit walking. Shortest-path distance uses projected segment lengths along shared OSM nodes. School and POI points connect to the nearest eligible segment with a straight-line connector of at most 100 m. Connections are included in route length. A route of at most 1,200 m forms an edge, corresponding to 15 minutes at 4.8 km/h. For a large [NYC Parks property](https://data.cityofnewyork.us/Recreation/Parks-Properties/enfh-gkve) with a unique candidate point and a unique property match, the route can end where a walkable at-grade segment crosses the park boundary. Other candidates use their recorded point. These crossings approximate entrances. The model does not account for hours, entry fees, conditions on individual sidewalks, or who actually walks the route.

The script caches the public inputs under `data/advan_forecast/school_network/` and writes the network under `outputs/advan_forecast/school_network/`. The GraphML contains both node sets, including isolates, with candidate IDs and walking weights. The edge CSV lists each reachable school–candidate pair with distance in meters and estimated minutes. The node tables include access or snap diagnostics and reachability counts. A borough CSV summarizes school coverage and the metadata JSON records the walking assumptions and checksums of the input versions.

### School access on the interactive map

The current map uses the 2025–26 NYSED [public](https://www.nysed.gov/information-reporting-services/public-school-enrollment) and [nonpublic](https://www.nysed.gov/information-reporting-services/nonpublic-school-enrollment) enrollment releases. The 2,673 schools include 1,875 public schools (including charters) and 798 private schools. Each school contributes its K–12 and ungraded enrollment, excluding pre-K. Schools with no verified NYC location are omitted. Locations primarily come from [NYS ITS](https://services6.arcgis.com/EbVsqZ18sv1kVJ3k/ArcGIS/rest/services/NYS_Schools/FeatureServer/layers), supplemented by DOE points and verified campus addresses. Boroughs follow the mapped locations.

The joint network contains 61,676 links to 3,210 of the 3,280 observed candidates. The [five measures](SCHOOL_ACCESS.md) use the same walking rules as the original NYCPS analysis. Enrollment, school locations and benchmarks now cover both sectors. Run the following command to rebuild the standalone viewer from the published network.

```sh
python src/advan_forecast/plot_school_network.py
```

The [interactive map](https://wenjie2079.github.io/nyc-third-spaces-capstone/) shows NYC medians below the map. Choose a borough to see local medians. Choose a school by map point, name, ID or directory row to compare its five measures with the borough and city. A location selector distinguishes schools at the same projected point. In **Browse and compare schools**, select **Public** or **Private** under **School sector** or keep **All sectors**. Combine this with a name or ID, access status and sort order. These directory controls affect only the list. The current map selection is shareable, for example [Queens](https://wenjie2079.github.io/nyc-third-spaces-capstone/?borough=Queens) or [P.S. 015](https://wenjie2079.github.io/nyc-third-spaces-capstone/?school=01M015).

Click the school field to pick another school or start typing. Use the × to return to the borough or city summary. All schools use the same circles in the overview. Selecting any school reveals all three legend symbols together. A square marks a selected public school, a diamond marks a selected [private school](https://wenjie2079.github.io/nyc-third-spaces-capstone/?school=310200145262) and circles mark reachable candidates. The sidebar and access panel headings show just the name.

Search accepts school names, numbers such as PS 15, 12-digit BEDS codes and verified public school DBNs. Public school names and DBNs come from [NYC DOE LCGMS](https://www.nycenet.edu/PublicApps/LCGMS.aspx) and [historical directory records](https://data.cityofnewyork.us/d/wg9x-4ke6). We matched 1,858 BEDS codes exactly and checked another 13 charter matches against school names, addresses and the last eight BEDS digits. Four public schools and all private schools use their NYSED names and BEDS codes. The viewer also accepts [longer names](school_name_completions.json) when the name stem and DBN agree. Calculations use one record per BEDS code.

The sidebar, map tooltips and two nearest candidate cards look up each destination in [poi_labels.json](poi_labels.json) by its original Advan ID. Hover over the name in a card or list for the source. The December 2026 snapshot has names for 2,239 of the 3,210 destinations reachable from at least one school. Other entries show a street or borough and “Name unavailable.” Keep IDs for analysis. Several records can share a name or address, and a matched business may differ from the operator at the time of a visit. Names do not change the category, rank, walk time or measures.

Each lookup entry stores a display label and its source. Use a specific Advan name when available. For generic labels, the snapshot uses these additional sources.

- Parks and playgrounds use [NYC Parks properties](https://data.cityofnewyork.us/d/enfh-gkve), [recreation sites](https://data.cityofnewyork.us/d/kcqe-vnci) and [playgrounds](https://data.cityofnewyork.us/d/j55h-3upk). Matches use the location description and geometry, polygon coverage or a unique property within 12 m.
- Business labels use normalized addresses, category and location. Sources include [restaurant inspections](https://data.cityofnewyork.us/d/43nn-pn8j), [liquor licenses](https://data.ny.gov/d/9s3h-dpkz), [salon and barber licenses](https://data.ny.gov/d/y3u4-jbgh), [retail food stores](https://data.ny.gov/d/9a8c-vfzj), [OpenStreetMap](https://www.openstreetmap.org/copyright) and [Overture Maps Places](https://docs.overturemaps.org/guides/places/) from October 2026. The [CDLA Permissive 2.0 text](CDLA-Permissive-2.0.txt) accompanies the viewer. Some gym labels come from a named Advan record at the same address within 10 m.
- Museum and library directories supplement the map for [New Museum](https://www.newmuseum.org/contact-us/), [Children’s Museum of Manhattan](https://cmom.org/), [The Jewish Museum](https://thejewishmuseum.org/), [Cooper Hewitt](https://www.cooperhewitt.org/visit/getting-here/) and [Queens Public Library](https://www.queenslibrary.org/).

Update the lookup when the candidate snapshot changes. Unmatched IDs default to “Name unavailable.”

The POI category filter recalculates all five measures and both benchmarks for that category. The borough selector limits the school cohort. Each candidate's 2SFCA demand includes all linked schools in both sectors, including schools across borough boundaries. The zero class on the map and in the directory includes 85 schools with zero destinations and two schools with no walking segment within 100 m when all categories are selected. Those two schools have missing values for all measures and are excluded from medians. No age or student suitability exclusions apply.

The standalone HTML embeds the full network. Straight map lines represent reachable pairs. Walking times retain the six decimals in the source CSV for calculations and display one decimal. Each school array contains its display ID, name, borough, projected x and y, route match, links, optional DOE building code, aggregate enrollment, sector and BEDS code. A link stores the candidate array index and walking time in minutes.

To update the joint snapshot from local routing results, pass `--combined path/to/routed --school-names path/to/web_names.csv` to the plotting script. Supply `schools.csv` with BEDS codes in `school_id`, names in `school_name`, borough, lon, lat, routable, sector and enrollment_k12. Supply `pois.csv` with id_store, category, lon and lat, and `links.csv` with school_id, id_store and walk_min. The optional public directory has columns `beds_id,dbn,location_name`. To reproduce the historical public-only viewer, use `--network outputs/advan_forecast/school_network` with the NYCPS snapshot or its school-level CSV via `--enrollment`. The separate `school_access_metrics.py` script still produces the historical public-only analysis.

Run `python src/advan_forecast/plot_school_network.py --publish-network` to regenerate the authorized GitHub Pages export. The viewer at `docs/index.html` automatically loads `docs/network.json` and supports school search, filters, and network links. The JSON contains the fields needed for the map and is publicly downloadable once deployed. The browser offers the local file picker if the online data cannot load. The GitHub Pages publishing source is the `/docs` folder on the analysis branch.

## Output fields

- 2025_model_selection.csv and 2026_holdout_metrics.csv contain one row per method and date. Known hit rate divides confirmed hits by the full top 100. Hit rate observed divides by top 100 candidates with sufficient follow-up.
- 2026_holdout_top100.csv lists the selected model's top 100 at each test origin with observed outcome and week counts.
- 2026_holdout_subgroups.csv summarizes those rows by borough and Advan category.
- latest_candidate_ranking.csv lists all eligible locations for the latest forecast. ranking_score is on the selected method's original scale and should be interpreted as a ranking signal.
- 2026_observed_candidates.csv lists the observed-period POIs with coverage, high-week counts, their median weekly indicators, and the `observed_candidate` flag.
- 2026_category_performance.csv reports observed candidate shares, comparable 13-week transition rates, expected counts under complete evaluation, and top-100 counts by POI category.
- `2026_cbg_candidates_per_10000_residents` and `2026-10-26_catboost_top100` are the observed and forecast map filenames in PDF and PNG formats.
- frozen_protocol.json records the model selected using 2025 and the outcome definition.
- selected_catboost.cbm contains the frozen model.

## Method references

- [Borsellino, Charles-Edwards, and Corcoran (2021), A Toolkit for Measuring Visitation in Third Places](https://doi.org/10.1007/s12061-020-09372-1) motivates dwell and visitation measures.
- [Finlay et al. (2026), Measuring “third places”](https://doi.org/10.1002/alz.71412) discusses Advan NAICS categories and the limits of attributing social function from business listings.
- [Hyndman and Athanasopoulos, Forecasting: Principles and Practice](https://otexts.com/fpp3/tscv.html) describes evaluation with a rolling forecast origin. The 13-week horizon and thresholds are project definitions.

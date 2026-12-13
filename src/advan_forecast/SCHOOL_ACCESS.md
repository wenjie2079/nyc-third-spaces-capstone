# Walking access to observed third-space candidates

The unit of analysis is a school record identified by its six-character ATS/DBN code. The 1,950 points from the August 2024 school layer represent 1,411 building codes and include programs. The network connects them to 3,280 Advan candidates observed between January 5 and October 25, 2026. It contains 44,748 links. No forecast or survey labels enter the calculation. See the [network methodology](README.md) for walking assumptions and the candidate rule.

## Reproduce the school results

From the repository root, run the following after generating the walking network.

```sh
python -m pip install openpyxl
python src/advan_forecast/school_access_metrics.py
```

The script reads the three school, POI and edge CSVs from outputs/advan_forecast/school_network and writes the analysis in its metrics subdirectory. The default enrollment source is the NYCPS 2025–26 Demographic Snapshot. The script downloads it if the specified workbook is absent. Input SHA-256 values appear in metadata.json.

For a portable rerun from the supplied ZIP, change into its top directory. Python 3.12 and the standard library suffice with the included extract.

```sh
python code/school_access_metrics.py --network inputs --enrollment inputs/nycps_enrollment_2025_26.csv --out rerun
python code/school_access_metrics.py --network inputs --enrollment inputs/nycps_enrollment_2025_26.csv --extra-edges sensitivity/edges_125m.csv --out rerun_125m
```

The second command changes only the access distance allowed from school points to the street network. The separate snap_sensitivity.py script reconstructs those extra edges from the project repository with the original spatial inputs. It requires the full project data and geospatial dependencies. Keep this analysis separate from the 100 m baseline. CSV output is UTF-8 with BOM. Treat DBNs, building codes and POI IDs as text. Excel and the HTML explorer summarize the snapshot. Changing an enrollment input in Excel does not rerun the spatial model.

## Five measures

1. **Degree.** Count distinct observed candidates reachable in 15 minutes. The network includes the straight connector cost within the 1,200 m walking budget at 4.8 km/h. The supplementary 5- and 10-minute counts are nested subsets of the original 15-minute links.
2. **Gravity.** Add 2^(-t/10) over eligible destinations, where t is walking time in minutes. The base half-life of ten minutes is an assumption. All POIs begin with unit weight. Additional columns show five- and fifteen-minute half-lives under the same walk limit.
3. **Shannon diversity.** Sum −p ln(p) across categories with positive shares p of the school's reachable candidate count. A single type yields zero. With no candidate the index is undefined. The category_counts column stores the composition.
4. **Redundancy.** Remove the closest candidate, breaking time ties by POI ID. Backups counts remaining candidates. Extra minutes equals the difference between the two shortest times. Retained share divides remaining gravity by starting gravity. An only option yields zero backups and zero retained share. With no destination there is no place to remove. Extra time requires a second candidate. Separately, poi_closure_impact.csv simulates losing each place individually and counts schools, distinct buildings and known enrollment losing their last option. This is a hypothetical removal and measures potential substitutes regardless of use or cost.
5. **Two-step floating catchment area (2SFCA).** Each candidate contributes one unit. Divide 1,000 by the sum of enrolled students at all linked schools with matched enrollment, then sum those contributions at each school. This gives opportunity units per 1,000 enrolled students under equal supply, with no actual capacity or non-school demand data. Only walking time determines membership. The method follows [Luo and Wang, 2003](https://pmc.ncbi.nlm.nih.gov/articles/PMC8238135/). For audit, the sum of each matched school's rate times its enrollment divided by 1,000 equals 3,191 places with known, positive demand.

## Interpreting the 2026 results

Degree and gravity use all 1,948 routed records, including 81 with no place. Shannon, backups and retained share use the 1,867 with at least one option. Extra minutes covers 1,754 with at least two. 2SFCA medians and enrollment statistics use 1,886 records with both a route match and a 2025–26 enrollment match. Medians are per school record and use each metric's eligible rows separately. The NYC result pools those rows. The analysis contains no student-level data or inferred travel by individual pupils.

The school point layer gives a single location per DBN. Different co-located DBNs contribute their own enrollment. Some DBNs include several program sites. A precise DBN match does not guarantee the location stayed fixed. Exact IDs link 1,888 school records to enrollment. No counts were imputed for 62 unmatched IDs, and 17 IDs in the current enrollment file were absent from the older network. Records with missing enrollment can receive a location-only value based on known nearby demand. The 1,083 matched, routed schools with at least one place also reachable by a school with missing enrollment carry the label Partial demand. Missing demand can bias these estimates upward. The label Matched describes only the network's own DBNs.

Schools with no route match have blank metrics. Extending only the origin connector limit to 125 m adds three links for 26Q067 and none for 26Q566. Only the separate sensitivity run reallocates demand for affected POIs. Thirteen candidate locations could not be matched to walkable segments. No candidate within the model does not establish that no suitable community space exists. Check fees, age rules, hours, safety, physical accessibility, resident perceptions and POI coverage before using these results for decisions.

## Sources

- [NYC DOE school point locations](https://data.cityofnewyork.us/Education/School-Point-Locations/jfju-ynrr)
- [NYCPS Demographic Snapshot](https://infohub.nyced.org/reports/students-and-schools/school-quality/information-and-data-overview), School tab A–D, 2025–26, version August 20, 2026. Charter counts follow the publisher's unaudited reporting convention.
- [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), December 5, 2026 network, and [NYC Parks properties](https://data.cityofnewyork.us/Recreation/Parks-Properties/enfh-gkve)
- Advan Weekly Patterns+ via Dewey and the [project analysis](https://github.com/wenjie2079/nyc-third-spaces-capstone/tree/analysis/advan-third-space-forecast/src/advan_forecast)

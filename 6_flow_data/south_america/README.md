# South America discharge processing

This workflow is maintained in
[CAMELS-SPAT-SA](https://github.com/IngriPetry/camels_spat_sa), a fork of
[CAMELS-SPAT](https://github.com/CH-Earth/camels_spat) for South America.

This directory owns the South America discharge curation workflow. It builds
from locally downloaded provider observations and bundled supporting inputs.
No earlier release, station table, observation export, or measured-date cache
is required. Downloading observations is a separate step.

Run commands from the repository root with Python 3.11 or newer:

```bash
python -m pip install -r 1_Python_setup/1_discharge_requirements.txt
python -B 6_flow_data/run_south_america.py check
python -B -m unittest discover -s python_tests -p 'test_discharge_*.py' -v
python -B 6_flow_data/run_south_america.py rebuild
python -B 6_flow_data/run_south_america.py metadata
python -B 6_flow_data/run_south_america.py stations
```

An existing compatible environment can be used; a full installation of the
legacy forcing/GIS requirements is not required for the discharge commands.
The rebuild driver selects the GDAL/PROJ data files belonging to its Python
environment, avoiding inherited settings from a different Conda environment.

## Data locations

`0_config/discharge_south_america.json` supplies paths relative to the repository:

| Setting | Default |
|---|---|
| Original observations | `../ALL_RAW_DATA_CAMELS_SPAT_SA_Q/` |
| Generated workspace | `../processing_data/temp/discharge_rebuild/` |
| Curated native-data release | `../processing_data/release/discharge/` |
| CAMELS-SPAT-SA metadata | `../processing_data/camels-spat-sa-data/` |
| Provider timing and statistic notes | `../processing_data/camels-spat-sa-data/provider_summary.csv` |
| Station working observations | `../processing_data/camels-spat-sa-data/basin_data/<site_id>/observations/` |

Raw observations and archived releases are protected from writes. Rebuild
subprocesses also reject reads from archived releases. The bulk provider collection
remains outside Git. Immutable metadata, five indispensable source recoveries, saved human
decisions, and regression fixtures are retained under `rebuild/inputs/` and
`rebuild/tests/` (approximately 20 MB for the migrated package).

## Procedure migration map

| Procedure | Repository-owned implementation |
|---|---|
| Provider readers and numeric/date/quality screening | `rebuild/src/availability_by_timestep.py` |
| Independent timestep assessment and native cadence classification | `rebuild/steps/assess_sources.py`, `rebuild/src/availability_by_timestep.py` |
| Venezuelan source metadata and coordinate recovery | `rebuild/steps/36_recover_venezuela_daily.py` |
| DGA archive partitioning, timestamp conflicts, repeat screening | `rebuild/steps/import_dga_zip.py`, `rebuild/steps/dga_quality.py` |
| INA latest-product policy and Peru identity protections | `rebuild/src/ina_product_policy.py`, `rebuild/src/peru_station_identity.py` |
| Duplicate evidence and pairwise-consistent consolidation | `rebuild/src/station_pipeline/`, `rebuild/steps/12*_*.py` |
| Saved human decisions and explicit source/product choices | `rebuild/steps/25_apply_review_decisions.py`, `rebuild/inputs/manual_review/` |
| Station tables and stable public identifiers | `rebuild/steps/13_publish_timestep_tables.py`, `31_check_station_ids.py` |
| Separate source-product and quality-date export | `rebuild/steps/14_export_separate_timeseries.py` |
| Spatial identity union and crosswalk | `rebuild/steps/build_delineation.py` |
| Native-data release, availability plots, independent validation | `rebuild/steps/publish_release.py`, `release_template/` |
| Master metadata and product bridge | `metadata.py`, `../../4_data_structure_prep/1_prepare_south_america_metadata.py` |
| Station working time-series layout | `station_data.py` (`stations` command) |
| Existing CAMELS-SPAT hourly integration and NetCDF routines | `../../python_cs_functions/time_processing.py` |

`MIGRATION_MANIFEST.csv` records original paths and hashes before the path adapters
and credential redaction were introduced. Scientific curation modules remain
byte-identical to their archived counterparts. Presentation and packaging files
have been adapted to the repository layout. Of the 50 bundled inputs, the archived
Venezuela `landing.html` has its embedded HydroShare Google Picker API key
replaced with a placeholder. This browser integration is unused by the discharge
rebuild; no station metadata or observations were changed. `rebuild/INPUT_MANIFEST.csv`
records the sanitized file's size and checksum. The original migration hashes
and copied historical validation report remain evidence of the original inputs
and run. New run logs are generated in the configured workspace and release.

## Rebuilding and resuming

The assessed observation cutoffs and scientific selection rules remain frozen
to reproduce the assessed observation snapshot. All 57,933 source/timestep date sets, the 761 normalized DGA
records, source-value samples, selected identities, and saved decisions must
match the bundled expectations. Deliberate new observations or rule changes
require reviewing the expectations for a subsequent dataset version.

The driver refuses to overwrite an existing completed release. A failed run can
resume from an earlier successful workspace:

```bash
python -B 6_flow_data/run_south_america.py rebuild --start-at assess
```

Use `rebuild --help` to list stages; `--stop-after STEP` limits a run. The final
publication stage creates a `.BUILDING` marker until validation succeeds. An
incomplete release must be inspected before choosing a fresh `--output` path;
the driver does not delete it automatically.

Exported releases carry their own `discharge_build_config.json` with relative
paths and fresh workspace/output defaults. Their `rebuild/rebuild.py` can run
independently of this repository.

## Master metadata

The metadata command reads the configured discharge release. It creates
`camels_spat_metadata.csv`, `camels_spat_unusable.csv`,
`discharge_products.csv`, and `discharge_metadata_provenance.json`.

There is one row per unique outlet. `site_id` and `Station_id` preserve the full
canonical ID. Country codes use ISO alpha-3; the daily/subdaily catalogue IDs,
providers, source codes, all main products, and explicit product choices remain
separate. Reported area is a reference area; it never substitutes for delineated
`Basin_area_km2`. The initial availability fields are calendar dates, not exact
subdaily timestamps. Missing-hour counts and time zones remain blank until
temporal processing establishes them.

Station observation directories can be created empty with `metadata --create-folders`.
The `stations` command creates and fills them with the curated source products.
Rebuilding metadata over an existing file requires an explicit `--overwrite`.
Existing time zones, missing-day/hour counts, temporal-status columns and links
to unchanged working products are retained. If a station with temporal results
has changed source products, selection or availability, rebuilding stops for
explicit reconciliation rather than carrying stale temporal results forward.
An incomplete temporal installation also blocks metadata replacement.

For a new working folder, metadata setup copies `provider_summary.csv` from the
release, falling back to the bundled template. An existing working summary is
left unchanged, including manually reviewed evidence and notes.

## Station working files

The station layout follows the original repository's `observations` naming:

```text
camels-spat-sa-data/
├── camels_spat_metadata.csv
├── discharge_products.csv
├── provider_summary.csv
└── basin_data/
    └── <site_id>/
        └── observations/
            ├── <site_id>_daily_<product_id>.csv.gz
            ├── <site_id>_daily_<product_id>.valid_dates.npz
            ├── <site_id>_subdaily_<product_id>.csv.gz
            ├── <site_id>_subdaily_<product_id>.valid_dates.npz
            └── discharge_products.csv
```

These are working copies of the independently rebuilt observations, with
byte-for-byte checksum verification. Every product remains separate, including
absorbed alternatives. The local index preserves provider catalogue IDs, roles,
statistics, explicit choices, and source paths. Daily and subdaily products are
placed under their shared canonical outlet using the crosswalk, even when their
provider IDs differ. A station has only the products actually available to it.

The global index gains `working_data_path` and `working_valid_dates_path`, relative
to `metadata_root`. Its original release paths remain available as provenance.
`station_data_provenance.json` records the copy/verification result. Reruns reuse
identical files and refuse to replace changed working files or indexes. Source
data and the validated release are never moved, linked for shared mutation, or
rewritten. Later standardized NetCDF files belong in the same `observations/`
directory. Copying native products does not perform temporal standardization.

## Temporal processing boundary

The reproduced release retains native source clocks and daily statistics. It is
not a standardized hourly NetCDF release. The working `provider_summary.csv` in
the configured `metadata_root` documents provider time conventions, daily
statistics, reporting intervals and supporting evidence. Use these notes when
implementing temporal processing, preserving the distinctions between verified
conventions and explicitly unresolved details. A bundled copy is also retained
in `release_template/`. The metadata bridge
does not assume a time zone, turn daily minima/maxima into means, combine
naturalized and observed flow, or automatically stitch products.

The original hourly routine has regression tests for volume conservation, zero
versus missing flow, boundary windows, duplicate timestamps, and NetCDF round
trips. Its pandas-3 frequency spelling, all-missing sums, unsupported terminal
hour, and nearest-observation boundary handling have been corrected. Applying
these routines to South America requires reviewed provider/product temporal
interpretation from the provider summary and quality mappings. Downloads and
dataset updates are deferred. Legacy USA/Canada download notebooks and
the whole-dataset publication script are not South America entry points.

Availability figures, maps and standardized-discharge time-series plots are
stored under the configured release's `plot_standalone/` folder.

## French Guiana daily temporal pilot

The first temporal adapter uses the documented HydroPortail/Hub'Eau UTC calendar
day: 00:00 UTC on the labeled day to 00:00 UTC the next calendar day. It runs on
three stations by default: `GF_50410001`, `GF_51430001`, and `GF_52410001`.
Each station's mean (`QmnJ`), minimum (`QINnJ`) and maximum (`QIXnJ`) remain
separate products. The adapter checks the convention in the working
`provider_summary.csv` before processing.

```bash
python -B 6_flow_data/run_south_america.py temporal-pilot
python -B 6_flow_data/run_south_america.py temporal-pilot --validate-only
```

Use repeated `--station SITE_ID` options to choose a different small station
set. Every selected station must have exactly one main-provider product of each
daily statistic. Existing pilot outputs are never overwritten. This pilot does
not add hourly processing or extend the observation snapshot.

For each product, the station's `observations/` folder gains
`<site_id>_daily_<product_id>_standardized.csv` and `.nc`. Both represent an
uninterpolated daily calendar covering the original product's date span.
`q_obs` is discharge in m³/s. Zero is retained; missing or excluded values are
NaN. `observation_status` distinguishes absent source dates (0), admitted dates
(1), and dates excluded by the existing curated mask (2). Every original source
field is preserved with a `source_` prefix, including quality codes, labels,
original L/s values and source provenance. The existing m³/s conversion is
checked against the L/s values and is not applied again. No additional provider
quality-code interpretation is introduced by this adapter.

NetCDF time coordinates mark interval starts; `time_bnds` records the full UTC
day. `q_obs.cell_methods` identifies `mean`, `minimum`, or `maximum`. The output
index records units, statistic, paths and hashes. Both formats are read back and
checked against every original field, admitted value, date and interval bound.

The working data root gains `temporal_pilot/products.csv`,
`temporal_pilot/validation_report.json` and a byte-for-byte backup of the master
metadata at `temporal_pilot/metadata_before.csv`. The master metadata gains UTC
daily time zones, `daily_temporal_status=pilot_complete` and daily missing-date
counts for the selected stations only. Missing dates mean no admitted value in
**any of that station's three daily statistics** between its first and last
admitted dates; these are not mean-only completeness counts. A separate
`daily_temporal_missing_day_basis` column records this definition. Subdaily time
zones and missing-hour counts remain untouched. Other stations' existing fields
are preserved, with the new pilot-status columns left blank.

An interrupted installation retains a `.BUILDING` marker and its metadata
backup for inspection. `--validate-only` checks source hashes, exported hashes,
CSV/NetCDF contents, provider-summary integrity and the selected metadata fields
without rewriting files. Downloading and updating datasets remain deferred.

### Time-series plots from the pilot NetCDFs

```bash
python -B 6_flow_data/run_south_america.py plot-timeseries
```

This reads the nine standardized NetCDFs identified by the pilot report and
checks their hashes, identities, units and UTC bounds. It creates 15 PNGs in
`../processing_data/release/discharge/plot_standalone/timeseries/`: one full-record
plot per product, one comparison of all three statistics per station, and one
comparison covering each station's latest 730 calendar days. Missing values
break lines; observations are not resampled or interpolated. Open `index.html`
in that folder to browse the plots. `timeseries_manifest.json` records input and
figure hashes. Existing figures require `--overwrite` to regenerate. At the
default release destination, plot regeneration also updates the generated-file
entries in `MANIFEST.csv` and reruns the release validator. Checksums of unchanged
source observations are retained. The release remains marked incomplete if
validation fails. A custom plot folder outside a release requires no release
manifest update.

The exported `plot_standalone/plot_discharge_timeseries.py` also runs directly
with `--root /path/to/camels-spat-sa-data` and an optional `--output` path.
Keep its companion `release_integrity.py` in the same folder.
The native-data release builder creates the availability plots; time-series
plots are generated separately after temporal processing produces NetCDFs.

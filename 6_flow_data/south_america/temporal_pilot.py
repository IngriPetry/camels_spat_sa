"""Standardize a small French Guiana daily-data pilot using documented UTC days.

No downloads, interpolation, hourly conversion, or cross-product merging occurs.
The original source products, quality masks and release remain unchanged.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import tempfile

import numpy as np
import pandas as pd
import xarray as xr

from metadata import read, safe_id, validate_output, write_csv
from config import SETTINGS

PROVIDER = "HYDROPORTAIL_FRENCH_GUIANA"
DEFAULT_STATIONS = ["GF_50410001", "GF_51430001", "GF_52410001"]
STATISTICS = {
    "daily_mean": ("QmnJ", "mean"),
    "daily_minimum": ("QINnJ", "minimum"),
    "daily_maximum": ("QIXnJ", "maximum"),
}
DAY = np.timedelta64(1, "D")
TIME_ENCODING = {"units": "days since 1970-01-01", "calendar": "proleptic_gregorian"}
MISSING_BASIS = "No admitted observation in any daily statistic between first and last admitted dates"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inside(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path escapes working directory: {relative}")
    return path


def check_summary(path):
    matches = [r for r in read(path) if r["source_key"] == PROVIDER]
    if len(matches) != 1:
        raise ValueError("Exactly one French Guiana provider summary is required")
    row = matches[0]
    expected = {"reporting_day_clock": "UTC / Temps Universel.",
                "reporting_day_start": "00:00", "reporting_day_end": "00:00 next calendar day",
                "reporting_day_status": "Daily platform window and clock documented."}
    if any(row.get(k) != v for k, v in expected.items()):
        raise ValueError("Provider summary no longer supports the pilot UTC-day convention; review the policy")
    return row


def table_for_product(root, product):
    """Keep source fields and explicitly distinguish admitted, excluded and absent dates."""
    statistic = product["aggregation"]
    if statistic not in STATISTICS or product["source"] != PROVIDER or product["timestep"] != "daily":
        raise ValueError("Unsupported provider, timestep or statistic")
    if product["unit"] not in {"m3/s", "m3 s-1"}:
        raise ValueError("Pilot expects discharge already normalized to m3/s")
    data = inside(root, product["working_data_path"])
    mask = inside(root, product["working_valid_dates_path"])
    for path, expected in [(data, product["data_sha256"]), (mask, product["valid_dates_sha256"])]:
        if sha(path) != expected:
            raise ValueError(f"Source checksum mismatch: {path.name}")
    source = pd.read_csv(data, dtype=str, keep_default_na=False)
    if source.empty:
        raise ValueError("Empty source product")
    times = pd.to_datetime(source["timestamp"], utc=True, errors="raise")
    if times.isna().any() or not (times == times.dt.normalize()).all():
        raise ValueError("Daily labels must be UTC calendar-day boundaries")
    if times.duplicated().any():
        raise ValueError("Duplicate source dates require explicit resolution")
    code, _ = STATISTICS[statistic]
    if not source["grandeur_hydro_elab"].eq(code).all():
        raise ValueError("Source product code disagrees with declared statistic")
    def number(value):
        try:
            return float(value)
        except ValueError:
            return np.nan
    numeric = source["discharge_m3_s"].map(number).to_numpy(dtype=float)
    litres = source["resultat_obs_elab"].map(number).to_numpy(dtype=float)
    comparable = np.isfinite(numeric) & np.isfinite(litres)
    if not np.array_equal(np.isfinite(numeric), np.isfinite(litres)) or not np.allclose(numeric[comparable], litres[comparable] / 1000, rtol=1e-12, atol=1e-12):
        raise ValueError("Original L/s values do not reproduce normalized m3/s values")
    with np.load(mask, allow_pickle=False) as archive:
        days = archive["valid_dates"]
    if days.ndim != 1 or days.dtype.kind not in "iu" or len(np.unique(days)) != len(days) or not len(days):
        raise ValueError("Invalid admitted-date mask")
    admitted_days = days.astype("datetime64[D]")
    source_days = times.to_numpy(dtype="datetime64[ns]").astype("datetime64[D]")
    if not np.isin(admitted_days, source_days).all():
        raise ValueError("Admitted date is absent from source observations")
    admitted = np.isin(source_days, admitted_days)
    missing_values = json.loads(product.get("missing_values_json", "[]"))
    invalid = ~np.isfinite(numeric) | np.isin(numeric, missing_values)
    if product.get("nonnegative_only", "False").lower() == "true":
        invalid |= numeric < 0
    if (admitted & invalid).any():
        raise ValueError("Admitted date contains invalid discharge")
    if len(days) != int(product["valid_measured_days"]):
        raise ValueError("Admitted dates disagree with product catalogue")
    source.index = pd.DatetimeIndex(times).tz_localize(None)
    source = source.add_prefix("source_")
    source["q_obs"] = np.where(admitted, numeric, np.nan)
    source["observation_status"] = np.where(admitted, 1, 2).astype("int8")
    calendar = pd.date_range(source.index.min(), source.index.max(), freq="D", name="time")
    table = source.reindex(calendar)
    table["observation_status"] = table["observation_status"].fillna(0).astype("int8")
    for key in table:
        if key.startswith("source_"):
            table[key] = table[key].fillna("")
    table.insert(0, "time_start_utc", calendar.strftime("%Y-%m-%dT00:00:00Z"))
    table.insert(1, "time_end_utc", (calendar + pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z"))
    return table, admitted_days


def dataset(table, product, summary, summary_hash):
    result = xr.Dataset(coords={"time": table.index.to_numpy(), "nv": [0, 1]})
    result["time_bnds"] = (("time", "nv"), np.column_stack([
        table.index.to_numpy(), (table.index + pd.Timedelta(days=1)).to_numpy()]))
    result["q_obs"] = ("time", table["q_obs"].to_numpy(dtype="float64"))
    result["observation_status"] = ("time", table["observation_status"].to_numpy(dtype="int8"))
    for key in table:
        if key.startswith("source_"):
            result[key] = ("time", table[key].to_numpy(dtype=str))
    result.attrs.update(
        title="CAMELS-SPAT-SA French Guiana daily temporal pilot",
        Conventions="CF-1.10", station=product["outlet_site_id"], country="GUF",
        provider=PROVIDER, product_id=product["product_id"], aggregation=product["aggregation"],
        source_role=product["source_role"], time_zone="UTC", timestamp_represents="interval_start",
        source_data_sha256=product["data_sha256"], source_valid_dates_sha256=product["valid_dates_sha256"],
        provider_summary_sha256=summary_hash, references=summary["reporting_day_sources"],
        quality_policy="Preserve provider codes; admission follows the curated product date mask",
        unit_policy="Source export already in m3/s; independently checked against original L/s divided by 1000",
        repository="https://github.com/IngriPetry/camels_spat_sa",
    )
    result.time.attrs.update(standard_name="time", bounds="time_bnds", time_zone="UTC")
    result.time_bnds.attrs.update(long_name="UTC calendar-day interval bounds", time_zone="UTC")
    result.q_obs.attrs.update(
        standard_name="water_volume_transport_in_river_channel", units="m3 s-1",
        long_name=product["aggregation"].replace("_", " ") + " discharge",
        cell_methods="time: " + STATISTICS[product["aggregation"]][1],
        ancillary_variables=" ".join(["observation_status"] + [k for k in [
            "source_code_qualification", "source_code_statut", "source_code_methode"] if k in table]))
    result.observation_status.attrs.update(
        long_name="Admission to the curated daily product",
        flag_values=np.array([0, 1, 2], dtype="int8"),
        flag_meanings="no_source_observation admitted_by_curated_mask excluded_by_curated_mask")
    for key in table:
        if key.startswith("source_"):
            result[key].attrs["long_name"] = "Unmodified source field: " + key.removeprefix("source_")
    return result


def validate_pair(csv_path, nc_path, table, product):
    """Read both exported formats back and compare every value, bound and source field."""
    frame = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    if len(frame) != len(table):
        raise ValueError("CSV row count changed")
    for key in ["time_start_utc", "time_end_utc"]:
        np.testing.assert_array_equal(frame[key], table[key])
    np.testing.assert_equal(np.array([float(v) if v else np.nan for v in frame.q_obs]), table.q_obs.to_numpy())
    np.testing.assert_array_equal(frame.observation_status.astype(int), table.observation_status)
    with xr.open_dataset(nc_path, engine="netcdf4") as ds:
        np.testing.assert_array_equal(ds.time.values, table.index.to_numpy())
        np.testing.assert_array_equal(ds.time_bnds.values[:, 0], table.index.to_numpy())
        np.testing.assert_array_equal(ds.time_bnds.values[:, 1], table.index.to_numpy() + DAY)
        np.testing.assert_equal(ds.q_obs.values, table.q_obs.to_numpy())
        np.testing.assert_array_equal(ds.observation_status.values, table.observation_status)
        if ds.q_obs.attrs["cell_methods"] != "time: " + STATISTICS[product["aggregation"]][1]:
            raise ValueError("NetCDF statistic changed")
        if ds.q_obs.attrs["units"] != "m3 s-1" or ds.time.attrs["time_zone"] != "UTC":
            raise ValueError("NetCDF unit or time zone changed")
        for key in table:
            if key.startswith("source_"):
                np.testing.assert_array_equal(frame[key], table[key])
                np.testing.assert_array_equal(ds[key].values, table[key].to_numpy(dtype=str))


def select_products(root, station_ids):
    rows = read(root / "discharge_products.csv")
    selected = []
    for station in station_ids:
        safe_id(station)
        products = [r for r in rows if r["outlet_site_id"] == station and r["timestep"] == "daily"]
        if len(products) != 3 or {r["aggregation"] for r in products} != set(STATISTICS):
            raise ValueError(f"Pilot requires exactly one mean, minimum and maximum product: {station}")
        if any(r["source"] != PROVIDER or r["source_role"] != "main" for r in products):
            raise ValueError(f"Pilot requires the French Guiana main-provider products: {station}")
        selected.extend(sorted(products, key=lambda r: r["aggregation"]))
    return selected


def validate_pilot(root, allow_incomplete=False):
    root = Path(root).resolve()
    report = json.loads((root / "temporal_pilot/validation_report.json").read_text())
    if not allow_incomplete and (not report["passed"] or (root / "temporal_pilot/.BUILDING").exists()):
        raise ValueError("Pilot installation is incomplete; inspect the backup and .BUILDING marker")
    if sha(root / "provider_summary.csv") != report["provider_summary_sha256"]:
        raise ValueError("Provider summary changed since the pilot")
    check_summary(root / "provider_summary.csv")
    products = {p["product_id"]: p for p in select_products(root, report["stations"])}
    if len(report["products"]) != len(products) or {r["product_id"] for r in report["products"]} != set(products):
        raise ValueError("Pilot report does not cover every selected product")
    if len(report["station_metadata"]) != len(report["stations"]) or {r["site_id"] for r in report["station_metadata"]} != set(report["stations"]):
        raise ValueError("Pilot report does not cover every selected station")
    admitted = {s: set() for s in report["stations"]}
    for item in report["products"]:
        product = products[item["product_id"]]
        table, days = table_for_product(root, product)
        admitted[product["outlet_site_id"]].update(days.astype(int).tolist())
        csv_path, nc_path = inside(root, item["csv_path"]), inside(root, item["netcdf_path"])
        if sha(csv_path) != item["csv_sha256"] or sha(nc_path) != item["netcdf_sha256"]:
            raise ValueError("Standardized output checksum changed")
        validate_pair(csv_path, nc_path, table, product)
    metadata = {r["site_id"]: r for r in read(root / "camels_spat_metadata.csv")}
    for station in report["station_metadata"]:
        dates = admitted[station["site_id"]]
        expected = dict(dv_flow_obs_timezone="UTC", flow_obs_missing_daily=str(max(dates)-min(dates)+1-len(dates)),
                        daily_temporal_status="pilot_complete", daily_temporal_missing_day_basis=MISSING_BASIS)
        if any(station.get(k) != v for k, v in expected.items()):
            raise ValueError("Pilot metadata report disagrees with recomputed admitted dates")
        for key, value in station.items():
            if metadata[station["site_id"]].get(key) != str(value):
                raise ValueError(f"Pilot metadata changed: {station['site_id']}/{key}")
    return report


def run_pilot(root, station_ids=None):
    root = Path(root).resolve()
    validate_output(SETTINGS["release"], root)
    station_ids = list(station_ids or DEFAULT_STATIONS)
    if len(set(station_ids)) != len(station_ids):
        raise ValueError("Repeated pilot station")
    summary_path = root / "provider_summary.csv"
    summary = check_summary(summary_path)
    summary_hash = sha(summary_path)
    products = select_products(root, station_ids)
    metadata_path = root / "camels_spat_metadata.csv"
    metadata_before = metadata_path.read_bytes()
    metadata_rows = read(metadata_path)
    metadata = {r["site_id"]: r for r in metadata_rows}
    if len(metadata) != len(metadata_rows):
        raise ValueError("Repeated master metadata station")
    run = root / "temporal_pilot"
    if run.exists():
        raise FileExistsError("Pilot already exists; use --validate-only to recheck it")
    targets = []
    for product in products:
        stem = safe_id(product["outlet_site_id"]) + "_daily_" + safe_id(product["product_id"]) + "_standardized"
        directory = inside(root, f"basin_data/{product['outlet_site_id']}/observations")
        if directory != root / "basin_data" / product["outlet_site_id"] / "observations":
            raise ValueError("Station directory must not be a symbolic link")
        for suffix in [".csv", ".nc"]:
            path = directory / (stem + suffix)
            if path.exists() or path.is_symlink():
                raise FileExistsError(f"Standardized output already exists: {path.name}")
            targets.append(path)
    report = dict(passed=False, provider=PROVIDER, stations=station_ids, time_zone="UTC",
                  interval="[00:00 UTC, 00:00 UTC next calendar day)",
                  provider_summary_sha256=summary_hash, script_sha256=sha(Path(__file__)),
                  missing_daily_definition=MISSING_BASIS, products=[], station_metadata=[])
    admitted_by_station = {s: set() for s in station_ids}
    # Stage and independently read back every product before installing anything.
    with tempfile.TemporaryDirectory(prefix="sa-temporal-pilot-") as directory:
        staging = Path(directory)
        for i, product in enumerate(products):
            table, days = table_for_product(root, product)
            admitted_by_station[product["outlet_site_id"]].update(days.astype(int).tolist())
            csv_path, nc_path = staging / targets[2*i].name, staging / targets[2*i+1].name
            table.to_csv(csv_path, index=False, float_format="%.17g")
            ds = dataset(table, product, summary, summary_hash)
            encoding = {"time": dict(TIME_ENCODING), "time_bnds": dict(TIME_ENCODING),
                        "q_obs": {"dtype": "float64", "_FillValue": np.nan, "zlib": True},
                        "observation_status": {"dtype": "int8", "_FillValue": None}}
            ds.to_netcdf(nc_path, engine="netcdf4", encoding=encoding)
            ds.close()
            validate_pair(csv_path, nc_path, table, product)
            report["products"].append(dict(
                site_id=product["outlet_site_id"], product_id=product["product_id"],
                aggregation=product["aggregation"], unit="m3 s-1", time_zone="UTC",
                csv_path=str(targets[2*i].relative_to(root)),
                netcdf_path=str(targets[2*i+1].relative_to(root)), csv_sha256=sha(csv_path),
                netcdf_sha256=sha(nc_path), source_data_sha256=product["data_sha256"],
                source_valid_dates_sha256=product["valid_dates_sha256"],
                calendar_days=len(table), admitted_days=int((table.observation_status == 1).sum()),
                excluded_days=int((table.observation_status == 2).sum()),
                missing_source_days=int((table.observation_status == 0).sum())))
        for oid, dates in admitted_by_station.items():
            row = metadata[oid]
            if row["daily_source"] != PROVIDER or int(row["daily_valid_measured_dates"]) != len(dates):
                raise ValueError("Pilot main-provider dates disagree with master metadata")
            changes = dict(site_id=oid, dv_flow_obs_timezone="UTC",
                           flow_obs_missing_daily=str(max(dates) - min(dates) + 1 - len(dates)),
                           daily_temporal_status="pilot_complete",
                           daily_temporal_missing_day_basis=MISSING_BASIS)
            for key, value in changes.items():
                if key in {"dv_flow_obs_timezone", "flow_obs_missing_daily", "daily_temporal_status"} and row.get(key) not in {None, "", value}:
                    raise ValueError(f"Existing temporal metadata conflicts: {oid}/{key}")
            row.update(changes)
            report["station_metadata"].append(changes)
        for row in metadata_rows:
            row.setdefault("daily_temporal_status", "")
            row.setdefault("daily_temporal_missing_day_basis", "")
        if metadata_path.read_bytes() != metadata_before or sha(summary_path) != summary_hash:
            raise ValueError("Metadata or provider summary changed during processing")
        # Source snapshots are checked again before installing the staged outputs.
        for product in products:
            for field, checksum in [("working_data_path", "data_sha256"), ("working_valid_dates_path", "valid_dates_sha256")]:
                if sha(inside(root, product[field])) != product[checksum]:
                    raise ValueError("Source changed during processing")
        run.mkdir()
        (run / ".BUILDING").write_text("Pilot installation and validation pending\n")
        (run / "metadata_before.csv").write_bytes(metadata_before)
        for target in targets:
            with (staging / target.name).open("rb") as source, target.open("xb") as destination:
                shutil.copyfileobj(source, destination)
        if metadata_path.read_bytes() != metadata_before:
            raise ValueError("Master metadata changed during installation; backup and pilot files retained for inspection")
        write_csv(metadata_path, metadata_rows)
        report["metadata_before_sha256"] = hashlib.sha256(metadata_before).hexdigest()
        report["metadata_after_sha256"] = sha(metadata_path)
        write_csv(run / "products.csv", report["products"])
        report_path = run / "validation_report.json"
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        validate_pilot(root, allow_incomplete=True)
        report["passed"] = True
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        (run / ".BUILDING").unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=SETTINGS["metadata_root"])
    parser.add_argument("--station", action="append", dest="stations")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    report = validate_pilot(args.root) if args.validate_only else run_pilot(args.root, args.stations)
    print(json.dumps({"passed": report["passed"], "stations": report["stations"],
                      "products": len(report["products"]), "report": str(args.root / "temporal_pilot/validation_report.json")}, indent=2))


if __name__ == "__main__":
    main()

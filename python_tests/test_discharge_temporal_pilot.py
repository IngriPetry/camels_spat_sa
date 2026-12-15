"""Test documented daily intervals, source fidelity and safe pilot installation."""
from pathlib import Path
import csv
import gzip
import json
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "6_flow_data/south_america"))
import temporal_pilot as pilot
from metadata import read, write_csv


class TemporalPilotChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.oid = "GF_TEST"
        self.directory = self.root / "basin_data" / self.oid / "observations"
        self.directory.mkdir(parents=True)
        write_csv(self.root / "provider_summary.csv", [dict(
            source_key=pilot.PROVIDER, reporting_day_clock="UTC / Temps Universel.",
            reporting_day_start="00:00", reporting_day_end="00:00 next calendar day",
            reporting_day_status="Daily platform window and clock documented.",
            reporting_day_sources="documented test evidence")])
        self.products = []
        for statistic, (code, _) in pilot.STATISTICS.items():
            source = self.directory / (statistic + ".csv.gz")
            with gzip.open(source, "wt", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["timestamp", "discharge_m3_s", "resultat_obs_elab", "grandeur_hydro_elab", "code_qualification", "libelle_qualification"])
                writer.writeheader()
                # Leap day is absent; March 1 is present but excluded by the mask.
                for day, q in [("2020-02-28", "0"), ("2020-03-01", "12.34"), ("2020-03-02", "0.07012345678912345")]:
                    writer.writerow(dict(timestamp=day, discharge_m3_s=q, resultat_obs_elab=str(float(q)*1000),
                                         grandeur_hydro_elab=code, code_qualification="20", libelle_qualification="Bonne"))
            mask = self.directory / (statistic + ".npz")
            np.savez_compressed(mask, valid_dates=np.array(["2020-02-28", "2020-03-02"], dtype="datetime64[D]").astype(int))
            self.products.append(dict(
                timestep="daily", outlet_site_id=self.oid, product_id=statistic, source=pilot.PROVIDER,
                aggregation=statistic, source_role="main", unit="m3/s", valid_measured_days="2",
                working_data_path=str(source.relative_to(self.root)), working_valid_dates_path=str(mask.relative_to(self.root)),
                data_sha256=pilot.sha(source), valid_dates_sha256=pilot.sha(mask), nonnegative_only="False", missing_values_json="[]"))
        write_csv(self.root / "discharge_products.csv", self.products)
        write_csv(self.root / "camels_spat_metadata.csv", [dict(
            site_id=self.oid, daily_source=pilot.PROVIDER, daily_valid_measured_dates="2",
            dv_flow_obs_timezone="", flow_obs_missing_daily="", iv_flow_obs_timezone="",
            flow_obs_missing_hourly="", custom_note="preserve this", dv_flow_obs_availability_start="28/02/20")])

    def test_leap_day_zero_missing_and_excluded_are_distinct(self):
        table, _ = pilot.table_for_product(self.root, self.products[0])
        self.assertEqual(len(table), 4)
        self.assertEqual(list(table.observation_status), [1, 0, 2, 1])
        self.assertEqual(table.q_obs.iloc[0], 0)
        self.assertTrue(np.isnan(table.q_obs.iloc[1:3]).all())
        self.assertEqual(table.source_discharge_m3_s.iloc[2], "12.34")
        self.assertEqual(table.q_obs.iloc[-1], float("0.07012345678912345"))
        self.assertEqual(table.time_end_utc.iloc[0], "2020-02-29T00:00:00Z")

    def test_end_to_end_statistic_bounds_quality_and_metadata(self):
        before = {p: p.read_bytes() for p in self.directory.iterdir()}
        metadata_before = (self.root / "camels_spat_metadata.csv").read_bytes()
        report = pilot.run_pilot(self.root, [self.oid])
        self.assertTrue(report["passed"])
        self.assertFalse((self.root / "temporal_pilot/.BUILDING").exists())
        self.assertEqual((self.root / "temporal_pilot/metadata_before.csv").read_bytes(), metadata_before)
        for p, data in before.items():
            self.assertEqual(p.read_bytes(), data)
        for item in report["products"]:
            with xr.open_dataset(self.root / item["netcdf_path"]) as ds:
                self.assertEqual(ds.q_obs.attrs["cell_methods"], "time: " + pilot.STATISTICS[item["aggregation"]][1])
                self.assertEqual(ds.q_obs.values[0], 0)
                self.assertEqual(ds.source_code_qualification.values[0], "20")
                self.assertEqual(ds.time_bnds.values[1, 0], np.datetime64("2020-02-29"))
                self.assertEqual(ds.time_bnds.values[1, 1], np.datetime64("2020-03-01"))
        row = read(self.root / "camels_spat_metadata.csv")[0]
        self.assertEqual(row["dv_flow_obs_timezone"], "UTC")
        self.assertEqual(row["flow_obs_missing_daily"], "2")
        self.assertEqual(row["custom_note"], "preserve this")
        self.assertEqual(row["dv_flow_obs_availability_start"], "28/02/20")
        self.assertEqual(row["iv_flow_obs_timezone"], "")
        self.assertEqual(row["flow_obs_missing_hourly"], "")
        self.assertTrue(pilot.validate_pilot(self.root)["passed"])
        with self.assertRaises(FileExistsError):
            pilot.run_pilot(self.root, [self.oid])

    def test_summary_changes_require_policy_review(self):
        rows = read(self.root / "provider_summary.csv")
        rows[0]["reporting_day_clock"] = "unknown"
        write_csv(self.root / "provider_summary.csv", rows)
        with self.assertRaisesRegex(ValueError, "convention"):
            pilot.run_pilot(self.root, [self.oid])
        self.assertFalse((self.root / "temporal_pilot").exists())

    def test_corrupt_source_stops_before_installation(self):
        (self.root / self.products[0]["working_data_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            pilot.run_pilot(self.root, [self.oid])
        self.assertFalse((self.root / "temporal_pilot").exists())

    def test_mismatched_statistic_and_duplicate_dates_are_rejected(self):
        p = self.products[0]
        path = self.root / p["working_data_path"]
        frame = pd.read_csv(path, dtype=str)
        frame["grandeur_hydro_elab"] = "QIXnJ"
        frame.to_csv(path, index=False, compression="gzip")
        p["data_sha256"] = pilot.sha(path)
        with self.assertRaisesRegex(ValueError, "code disagrees"):
            pilot.table_for_product(self.root, p)
        frame["grandeur_hydro_elab"] = "QmnJ"
        frame.loc[1, "timestamp"] = frame.loc[0, "timestamp"]
        frame.to_csv(path, index=False, compression="gzip")
        p["data_sha256"] = pilot.sha(path)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            pilot.table_for_product(self.root, p)

    def test_double_unit_conversion_is_rejected(self):
        p = self.products[0]
        path = self.root / p["working_data_path"]
        frame = pd.read_csv(path)
        frame["discharge_m3_s"] /= 1000
        frame.to_csv(path, index=False, compression="gzip")
        p["data_sha256"] = pilot.sha(path)
        with self.assertRaisesRegex(ValueError, "L/s"):
            pilot.table_for_product(self.root, p)

    def test_modified_export_is_detected(self):
        report = pilot.run_pilot(self.root, [self.oid])
        (self.root / report["products"][0]["csv_path"]).write_text("changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            pilot.validate_pilot(self.root)

    def test_incomplete_report_and_omitted_product_are_rejected(self):
        pilot.run_pilot(self.root, [self.oid])
        path = self.root / "temporal_pilot/validation_report.json"
        report = json.loads(path.read_text())
        report["passed"] = False
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            pilot.validate_pilot(self.root)
        report["passed"] = True
        report["products"].pop()
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "every selected product"):
            pilot.validate_pilot(self.root)

    def test_metadata_conflict_does_not_write_outputs(self):
        rows = read(self.root / "camels_spat_metadata.csv")
        rows[0]["dv_flow_obs_timezone"] = "UTC-03"
        write_csv(self.root / "camels_spat_metadata.csv", rows)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            pilot.run_pilot(self.root, [self.oid])
        self.assertFalse((self.root / "temporal_pilot").exists())
        self.assertEqual(list(self.directory.glob("*_standardized.*")), [])


if __name__ == "__main__":
    unittest.main()

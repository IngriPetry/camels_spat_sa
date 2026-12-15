"""Check source identity and availability semantics across the metadata bridge."""
from pathlib import Path
import csv
import importlib.util
import json
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sa_metadata", ROOT / "6_flow_data/south_america/metadata.py")
metadata = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metadata)


def write(path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def fixture(root):
    write(root / "delineation/stations.csv", [dict(site_id="CL_001", latitude=-35, longitude=-71, name="River", country="Chile", main_source="CR2", drainage_area_km2=123)])
    write(root / "delineation/station_crosswalk.csv", [dict(timestep=g, site_id=s, delineation_site_id="CL_001") for g, s in [("daily", "CL_001"), ("subdaily", "CL_DGA_001")]])
    for group, sid, source in [("daily", "CL_001", "CR2"), ("subdaily", "CL_DGA_001", "DGA")]:
        write(root / group / "stations.csv", [dict(site_id=sid, source_station_id="001", main_source=source, valid_measured_days=366, start_date="2000-01-01", end_date="2001-01-01", coordinate_check_needed="False")])
        write(root / group / "products.csv", [dict(product_id=f"{group}_p{i}", site_id=sid, source=source, source_role="main", selected_by_user=str(i == 1), aggregation="unspecified", flow_type="river_discharge") for i in [0, 1]])


class MetadataChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.release = self.root / "release"
        fixture(self.release)

    def test_independent_sources_and_explicit_choices(self):
        rows, unavailable, products = metadata.build_tables(self.release)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["site_id"], row["Station_id"]), ("CL_001", "CL_001"))
        self.assertEqual(row["Country"], "CHL")
        self.assertEqual(row["daily_source"], "CR2")
        self.assertEqual(row["subdaily_source"], "DGA")
        self.assertEqual(row["subdaily_site_id"], "CL_DGA_001")
        self.assertEqual(row["daily_selected_product_id"], "daily_p1")
        self.assertEqual(len(json.loads(row["daily_main_product_ids"])), 2)
        self.assertEqual(len(products), 4)
        self.assertFalse(unavailable)

    def test_no_invented_hourly_coverage_timezone_or_delineated_area(self):
        rows, _, _ = metadata.build_tables(self.release)
        row = rows[0]
        self.assertEqual(row["flow_obs_missing_hourly"], "")
        self.assertEqual(row["flow_obs_missing_daily"], "")
        self.assertEqual(row["iv_flow_obs_timezone"], "")
        self.assertEqual(row["Basin_area_km2"], -999)
        self.assertEqual(row["Ref_area_1_km2"], "123")

    def test_missing_timestep_does_not_remove_outlet(self):
        write(self.release / "subdaily/stations.csv", [], ["site_id"])
        write(self.release / "subdaily/products.csv", [], ["product_id"])
        write(self.release / "delineation/station_crosswalk.csv", [dict(timestep="daily", site_id="CL_001", delineation_site_id="CL_001")])
        rows, unavailable, _ = metadata.build_tables(self.release)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["has_subdaily"])
        self.assertEqual(unavailable[0]["Missing"], "iv")

    def test_reject_ambiguous_crosswalk(self):
        path = self.release / "delineation/station_crosswalk.csv"
        rows = metadata.read(path)
        write(path, rows + rows[:1])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            metadata.build_tables(self.release)

    def test_write_provenance_without_creating_station_folders(self):
        output = self.root / "metadata"
        result = metadata.create_metadata(self.release, output)
        self.assertEqual(result["outlets"], 1)
        self.assertEqual(len(result["inputs_sha256"]), 6)
        self.assertFalse((output / "basin_data").exists())
        with self.assertRaises(FileExistsError):
            metadata.create_metadata(self.release, output)

    def test_station_folders_use_canonical_id(self):
        output = self.root / "metadata"
        metadata.create_metadata(self.release, output, create_folders=True)
        self.assertTrue((output / "basin_data/CL_001/observations").is_dir())
        self.assertFalse((output / "basin_data/CHL_CL_001").exists())

    def test_provider_summary_is_created_but_existing_notes_are_not_overwritten(self):
        output = self.root / "metadata"
        supplied = b"source_key,notes\nCR2,release evidence\n"
        (self.release / "provider_summary.csv").write_bytes(supplied)
        metadata.create_metadata(self.release, output)
        self.assertEqual((output / "provider_summary.csv").read_bytes(), supplied)
        edited = b"source_key,notes\nCR2,user-reviewed evidence\n"
        (output / "provider_summary.csv").write_bytes(edited)
        metadata.create_metadata(self.release, output, overwrite=True)
        self.assertEqual((output / "provider_summary.csv").read_bytes(), edited)

    def test_missing_release_summary_uses_bundled_copy(self):
        output = self.root / "metadata"
        metadata.create_metadata(self.release, output)
        self.assertEqual((output / "provider_summary.csv").read_bytes(), (metadata.TEMPLATE / "provider_summary.csv").read_bytes())

    def prepare_temporal_results(self, output):
        metadata.create_metadata(self.release, output)
        rows = metadata.read(output / "camels_spat_metadata.csv")
        rows[0].update(dv_flow_obs_timezone="UTC", flow_obs_missing_daily="4",
                       daily_temporal_status="pilot_complete", daily_temporal_missing_day_basis="documented basis")
        metadata.write_csv(output / "camels_spat_metadata.csv", rows)
        products = metadata.read(output / "discharge_products.csv")
        for p in products:
            p.update(working_data_path=f"basin_data/CL_001/observations/{p['product_id']}.csv.gz",
                     working_valid_dates_path=f"basin_data/CL_001/observations/{p['product_id']}.npz")
        metadata.write_csv(output / "discharge_products.csv", products)
        return rows, products

    def test_overwrite_retains_temporal_results_and_working_paths(self):
        output = self.root / "metadata"
        rows, products = self.prepare_temporal_results(output)
        report = metadata.create_metadata(self.release, output, overwrite=True)
        after = metadata.read(output / "camels_spat_metadata.csv")[0]
        for key in ["dv_flow_obs_timezone", "flow_obs_missing_daily", "daily_temporal_status", "daily_temporal_missing_day_basis"]:
            self.assertEqual(after[key], rows[0][key])
        self.assertEqual(metadata.read(output / "discharge_products.csv"), products)
        self.assertEqual(report["temporal_metadata_preserved_stations"], 1)

    def test_changed_source_refuses_to_reuse_temporal_results(self):
        output = self.root / "metadata"
        self.prepare_temporal_results(output)
        before = {p.name:p.read_bytes() for p in output.iterdir() if p.is_file()}
        path = self.release / "daily/products.csv"
        rows = metadata.read(path)
        rows[0]["aggregation"] = "daily_mean"
        write(path, rows)
        with self.assertRaisesRegex(ValueError, "Source product changed"):
            metadata.create_metadata(self.release, output, overwrite=True)
        self.assertEqual(before, {p.name:p.read_bytes() for p in output.iterdir() if p.is_file()})

    def test_incomplete_temporal_installation_blocks_metadata_overwrite(self):
        output = self.root / "metadata"
        self.prepare_temporal_results(output)
        (output / "temporal_pilot").mkdir()
        (output / "temporal_pilot/.BUILDING").write_text("pending")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            metadata.create_metadata(self.release, output, overwrite=True)


if __name__ == "__main__":
    unittest.main()

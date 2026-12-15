"""Plot updates must refresh their own checksums without hiding source changes."""
from pathlib import Path
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "6_flow_data/south_america/release_template/plot_standalone"))
import release_integrity as integrity


class ReleaseIntegrityChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.release = self.root / "release"
        self.output = self.release / "plot_standalone/timeseries"
        self.output.mkdir(parents=True)
        (self.release / "observations.csv").write_text("date,q\n2000-01-01,0\n")
        (self.release / "validate_release.py").write_text('''from pathlib import Path
import csv,hashlib,json,sys
root=Path(__file__).resolve().parent
with (root/'MANIFEST.csv').open() as f: rows=list(csv.DictReader(f))
for row in rows:
 p=root/row['path']
 if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=row['sha256']:sys.exit(2)
actual={str(p.relative_to(root)) for p in root.rglob('*') if p.is_file() and p.name not in {'MANIFEST.csv','validation_report.json','.BUILDING'}}
if actual!={r['path'] for r in rows}:sys.exit(3)
(root/'validation_report.json').write_text(json.dumps({'passed':True}))
''')
        (self.release / "validation_report.json").write_text(json.dumps({"passed": True}))
        self.rows = [dict(path=str(p.relative_to(self.release)), bytes=p.stat().st_size,
                          sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                     for p in self.release.rglob('*') if p.is_file() and p.name != "validation_report.json"]
        with (self.release / "MANIFEST.csv").open("w", newline="") as f:
            writer=csv.DictWriter(f,fieldnames=["path","bytes","sha256"])
            writer.writeheader();writer.writerows(self.rows)

    def test_plot_addition_updates_manifest_and_runs_validator(self):
        self.assertEqual(integrity.release_for_output(self.output), self.release)
        previous = integrity.begin_update(self.release)
        figure = self.output / "station.png"
        figure.write_bytes(b"generated plot bytes")
        integrity.finish_update(self.release, previous, [figure])
        self.assertFalse((self.release / ".BUILDING").exists())
        self.assertTrue(json.loads((self.release / "validation_report.json").read_text())["passed"])
        with (self.release / "MANIFEST.csv").open() as f:
            rows = {r['path']:r for r in csv.DictReader(f)}
        self.assertIn("plot_standalone/timeseries/station.png", rows)
        for old in self.rows:
            self.assertEqual(rows[old['path']]['sha256'], old['sha256'])

    def test_corrupted_observations_cannot_be_resigned_by_plot_update(self):
        previous = integrity.begin_update(self.release)
        (self.release / "observations.csv").write_text("corrupted observation")
        figure = self.output / "station.png"
        figure.write_bytes(b"generated plot bytes")
        with self.assertRaises(subprocess.CalledProcessError):
            integrity.finish_update(self.release, previous, [figure])
        self.assertTrue((self.release / ".BUILDING").exists())
        self.assertFalse(json.loads((self.release / "validation_report.json").read_text())["passed"])
        with (self.release / "MANIFEST.csv").open() as f:
            rows = {r['path']:r for r in csv.DictReader(f)}
        old = next(r for r in self.rows if r['path']=='observations.csv')
        self.assertEqual(rows['observations.csv']['sha256'], old['sha256'])

    def test_external_plot_output_does_not_target_a_release(self):
        self.assertIsNone(integrity.release_for_output(self.root / "external_plots"))
        self.assertFalse((self.release / ".BUILDING").exists())
        with self.assertRaisesRegex(ValueError, "plot_standalone"):
            integrity.release_for_output(self.release / "daily/figures")

    def test_incomplete_release_is_not_used_for_plotting(self):
        integrity.begin_update(self.release)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            integrity.release_for_output(self.output)

    def test_only_plot_files_can_receive_new_checksums(self):
        previous = integrity.begin_update(self.release)
        with self.assertRaisesRegex(ValueError, "Only generated"):
            integrity.finish_update(self.release, previous, [self.release / "observations.csv"])


if __name__ == "__main__":
    unittest.main()

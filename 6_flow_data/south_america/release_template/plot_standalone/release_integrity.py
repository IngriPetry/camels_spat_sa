"""Refresh generated plot entries without replacing checksums of source data."""
from pathlib import Path
import csv
import hashlib
import json
import subprocess
import sys


def release_for_output(output):
    output = Path(output).resolve()
    for parent in output.parents:
        if (parent / "MANIFEST.csv").is_file() and (parent / "validate_release.py").is_file():
            if not output.is_relative_to(parent / "plot_standalone"):
                raise ValueError("Release plots must be written under plot_standalone")
            if (parent / ".BUILDING").exists():
                raise ValueError("Release is already marked incomplete; inspect it before plotting")
            report = parent / "validation_report.json"
            if not report.is_file() or not json.loads(report.read_text()).get("passed"):
                raise ValueError("Validate the existing release before updating its plots")
            return parent
    return None


def begin_update(release):
    release = Path(release).resolve()
    with (release / "MANIFEST.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len({r["path"] for r in rows}) != len(rows):
        raise ValueError("Repeated path in existing release manifest")
    for row in rows:
        if not (release / row["path"]).resolve().is_relative_to(release):
            raise ValueError("Existing manifest contains a path outside the release")
    with (release / ".BUILDING").open("x") as handle:
        handle.write("Plot regeneration and integrity validation pending\n")
    (release / "validation_report.json").write_text(json.dumps({
        "passed": False, "validation": "Plot regeneration and integrity validation pending"}) + "\n")
    return rows


def finish_update(release, previous_rows, changed_files):
    release = Path(release).resolve()
    rows = {r["path"]: dict(r) for r in previous_rows}
    for path in changed_files:
        path = Path(path).resolve()
        if not path.is_relative_to(release / "plot_standalone") or not path.is_file():
            raise ValueError("Only generated plot-package files can be refreshed")
        relative = str(path.relative_to(release))
        rows[relative] = dict(path=relative, bytes=path.stat().st_size,
                              sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    # Unchanged files retain their old expected hashes, so corruption cannot be
    # hidden by refreshing the plot manifest.
    temporary = release / "MANIFEST.csv.tmp"
    with temporary.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "bytes", "sha256"])
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(rows))
    temporary.replace(release / "MANIFEST.csv")
    print("Checking release integrity after plot regeneration...", flush=True)
    subprocess.run([sys.executable, "-B", str(release / "validate_release.py")], check=True)
    if not json.loads((release / "validation_report.json").read_text()).get("passed"):
        raise ValueError("Release validator did not confirm success")
    (release / ".BUILDING").unlink()

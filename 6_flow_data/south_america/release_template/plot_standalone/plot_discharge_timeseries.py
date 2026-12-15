"""Plot standardized French Guiana daily NetCDFs without changing observations.

Run with --root pointing to camels-spat-sa-data. The pilot validation report
identifies the input files. PNGs and an HTML gallery go to --output.
"""
from pathlib import Path
from collections import defaultdict
import argparse
import csv
import hashlib
import html
import json
import re
import shutil
import tempfile

import numpy as np
import xarray as xr
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from release_integrity import release_for_output, begin_update, finish_update

STYLE = {
    "daily_mean": ("Daily mean", "#1764ab"),
    "daily_minimum": ("Daily minimum", "#00856a"),
    "daily_maximum": ("Daily maximum", "#d55e00"),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def series(root):
    """Read every product listed by the completed pilot; check hashes and UTC bounds."""
    report_path = root / "temporal_pilot/validation_report.json"
    report = json.loads(report_path.read_text())
    if not report["passed"] or (report_path.parent / ".BUILDING").exists():
        raise ValueError("Temporal pilot is not completely validated")
    result = defaultdict(dict)
    inputs = []
    for item in report["products"]:
        station, statistic = item["site_id"], item["aggregation"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", station) or statistic not in STYLE:
            raise ValueError("Unexpected station identifier or daily statistic")
        if statistic in result[station]:
            raise ValueError("Duplicate station/statistic in pilot report")
        path = (root / item["netcdf_path"]).resolve()
        if not path.is_relative_to(root) or sha(path) != item["netcdf_sha256"]:
            raise ValueError("Pilot NetCDF path or checksum is invalid")
        with xr.open_dataset(path, engine="netcdf4") as ds:
            if (ds.attrs.get("station") != station or ds.attrs.get("aggregation") != statistic
                    or ds.q_obs.attrs.get("units") != "m3 s-1" or ds.time.attrs.get("time_zone") != "UTC"):
                raise ValueError("NetCDF identity, unit or time convention differs from pilot policy")
            times = ds.time.values.astype("datetime64[ns]")
            values = ds.q_obs.values.astype(float)
            status = ds.observation_status.values
            if not len(times) or not np.all(np.diff(times) == np.timedelta64(1, "D")):
                raise ValueError("NetCDF time axis is not a complete daily calendar")
            if (not np.array_equal(ds.time_bnds.values[:, 0], times)
                    or not np.array_equal(ds.time_bnds.values[:, 1], times + np.timedelta64(1, "D"))):
                raise ValueError("NetCDF UTC day bounds are invalid")
            if np.isfinite(values[status != 1]).any() or not np.isfinite(values[status == 1]).all():
                raise ValueError("Discharge values disagree with observation admission flags")
            result[station][statistic] = (times.copy(), values.copy())
        inputs.append(dict(site_id=station, aggregation=statistic, netcdf_path=item["netcdf_path"],
                           sha256=item["netcdf_sha256"], calendar_days=len(times), admitted_values=int(np.isfinite(values).sum())))
    if set(result) != set(report["stations"]) or any(set(v) != set(STYLE) for v in result.values()):
        raise ValueError("Pilot does not contain all three statistics for every listed station")
    return result, inputs, sha(report_path)


def figure(path, station, products, title, start=None, end=None):
    fig, ax = plt.subplots(figsize=(13, 4.5), layout="constrained")
    for statistic in STYLE:
        if statistic not in products:
            continue
        times, values = products[statistic]
        if start is not None:
            keep = (times >= start) & (times <= end)
            times, values = times[keep], values[keep]
        label, color = STYLE[statistic]
        # Keep NaNs in place so missing dates break the line; no interpolation.
        ax.plot(times, values, color=color, label=label, linewidth=0.8, alpha=0.85)
    if start is not None:
        ax.set_xlim(start, end)
    locator = mdates.AutoDateLocator(minticks=5, maxticks=10)
    ax.xaxis.set_major_locator(locator)
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    ax.set(title=station + " — " + title, xlabel="Date (UTC)", ylabel="Discharge (m³/s)")
    ax.grid(alpha=0.22)
    ax.legend(loc="upper left", frameon=False, ncols=len(products))
    fig.text(0.995, 0.005, "UTC day 00:00–00:00 next day · gaps preserved · original daily statistics",
             ha="right", va="bottom", fontsize=8, color="#555555")
    fig.savefig(path, dpi=160, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def plot(root, output, overwrite=False):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output == root or output.is_relative_to(root):
        raise ValueError("Keep plot output separate from the working NetCDF data tree")
    release = release_for_output(output)
    data, inputs, report_hash = series(root)
    if output.exists() and any(output.iterdir()) and not overwrite:
        raise FileExistsError("Plot output already contains files; use --overwrite to regenerate named plot files")
    plots = []
    with tempfile.TemporaryDirectory(prefix="sa-timeseries-plots-") as directory:
        staging = Path(directory)
        for station, products in sorted(data.items()):
            for statistic in STYLE:
                name = f"{station}_{statistic}.png"
                figure(staging / name, station, {statistic: products[statistic]}, STYLE[statistic][0] + ": full record")
                plots.append(dict(site_id=station, view=statistic, file=name))
            name = f"{station}_daily_statistics.png"
            figure(staging / name, station, products, "Daily mean, minimum and maximum: full records")
            plots.append(dict(site_id=station, view="all_statistics", file=name))
            end = max(p[0][-1] for p in products.values())
            start = end - np.timedelta64(729, "D")
            name = f"{station}_recent_730_days.png"
            figure(staging / name, station, products, "Daily statistics: latest 730 calendar days", start, end)
            plots.append(dict(site_id=station, view="recent_730_days", file=name))
        sections = []
        for station in sorted(data):
            cards = []
            for item in [p for p in plots if p["site_id"] == station]:
                file = html.escape(item["file"], quote=True)
                cards.append(f'<figure><a href="{file}"><img loading="lazy" src="{file}" alt="{file}"></a><figcaption>{file}</figcaption></figure>')
            sections.append(f'<section><h2>{html.escape(station)}</h2>{"".join(cards)}</section>')
        gallery = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>French Guiana discharge time series</title>'
                   '<style>body{font:16px system-ui;max-width:1400px;margin:32px auto;padding:0 20px;color:#15202b}'
                   'figure{margin:20px 0}img{width:100%;height:auto;border:1px solid #ddd}figcaption{font-size:13px;color:#555}'
                   'h2{margin-top:45px}</style><h1>French Guiana daily discharge — temporal pilot</h1>'
                   '<p>Direct plots of standardized NetCDF discharge in m³/s. Means, minima and maxima remain separate.'
                   ' Missing dates break the lines. Each timestamp labels the start of a UTC calendar day.</p>'
                   + ''.join(sections) + '</html>')
        (staging / "index.html").write_text(gallery, encoding="utf-8")
        for item in plots:
            item["sha256"] = sha(staging / item["file"])
        manifest = dict(stations=sorted(data), input_netcdfs=inputs, pilot_report_sha256=report_hash,
                        script_sha256=sha(Path(__file__)), plots=plots, interpolation=False, resampling=False)
        (staging / "timeseries_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        previous = begin_update(release) if release else None
        output.mkdir(parents=True, exist_ok=True)
        changed = []
        for path in staging.iterdir():
            if (output / path.name).exists() and not overwrite:
                raise FileExistsError(path.name)
            shutil.copy2(path, output / path.name)
            changed.append(output / path.name)
        if release:
            finish_update(release, previous, changed)
    return dict(stations=sorted(data), input_netcdfs=len(inputs), png_files=len(plots),
                gallery=str(output / "index.html"), release_validation="passed" if release else "not_applicable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "timeseries")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    print(json.dumps(plot(args.root, args.output, args.overwrite), indent=2))


if __name__ == "__main__":
    main()

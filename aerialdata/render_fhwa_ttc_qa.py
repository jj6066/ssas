#!/usr/bin/env python3
"""Render geometry QA for an FHWA TTC dry-run without changing application UI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


SEVERITY_COLOURS = {
    "critical": "#d7191c",
    "high": "#fdae61",
    "moderate": "#2c7bb6",
}
TYPE_MARKERS = {
    "following_or_lane_change": "o",
    "crossing_or_merging": "s",
    "oncoming": "^",
}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--result-dir", type=Path, required=True)
    result.add_argument("--aerial-map", type=Path, required=True)
    result.add_argument("--grid-meters", type=float, required=True)
    result.add_argument("--montage-count", type=int, default=20)
    return result


def main() -> int:
    arguments = parser().parse_args()
    events = json.loads((arguments.result_dir / "events.json").read_text())
    samples = json.loads((arguments.result_dir / "samples.json").read_text())
    summary = json.loads((arguments.result_dir / "summary.json").read_text())
    image = plt.imread(arguments.aerial_map)
    height_m = image.shape[0] * arguments.grid_meters
    width_m = image.shape[1] * arguments.grid_meters
    coordinate_system = (summary.get("parameters") or {}).get("coordinate_system", "metric_y_up")
    y_down = str(coordinate_system).endswith("y_down")
    extent = (0.0, width_m, height_m, 0.0) if y_down else (0.0, width_m, 0.0, height_m)

    figure, axis = plt.subplots(figsize=(7.5, 18), constrained_layout=True)
    axis.imshow(image, extent=extent, origin="upper")
    for encounter, marker in TYPE_MARKERS.items():
        rows = [row for row in events if row["encounter_type"] == encounter]
        axis.scatter(
            [row["predicted_collision_x_m"] for row in rows],
            [row["predicted_collision_y_m"] for row in rows],
            c=[SEVERITY_COLOURS[row["severity"]] for row in rows],
            marker=marker,
            s=34,
            linewidths=0.7,
            edgecolors="white",
            alpha=0.9,
            label=encounter,
        )
    axis.set(
        xlim=(0, width_m),
        ylim=((height_m, 0) if y_down else (0, height_m)),
        xlabel="calibrated x (m)",
        ylabel="calibrated y (m)",
    )
    axis.set_title(f"FHWA TTC predicted collision positions — {len(events)} dry-run events")
    axis.legend(loc="lower left", fontsize=8, framealpha=0.9)
    figure.savefig(arguments.result_dir / "predicted-collision-map.png", dpi=180)
    plt.close(figure)

    sample_index = {
        (row["vehicle_1_id"], row["vehicle_2_id"], row["frame_number"]): row
        for row in samples
    }
    selected = sorted(events, key=lambda row: (row["minimum_ttc_seconds"], row["critical_time_seconds"]))[
        : arguments.montage_count
    ]
    columns = 4
    rows_count = (len(selected) + columns - 1) // columns
    figure, axes = plt.subplots(rows_count, columns, figsize=(16, 4.8 * rows_count), constrained_layout=True)
    axes_flat = list(getattr(axes, "flat", [axes]))
    for axis, event in zip(axes_flat, selected):
        sample = sample_index[(event["vehicle_1_id"], event["vehicle_2_id"], event["critical_frame"])]
        points = [
            (sample["vehicle_1_observation_x_m"], sample["vehicle_1_observation_y_m"]),
            (sample["vehicle_2_observation_x_m"], sample["vehicle_2_observation_y_m"]),
            (sample["predicted_collision_x_m"], sample["predicted_collision_y_m"]),
        ]
        xs, ys = zip(*points)
        centre_x = (min(xs) + max(xs)) / 2.0
        centre_y = (min(ys) + max(ys)) / 2.0
        radius = max(5.0, (max(xs) - min(xs)) / 2.0 + 2.0, (max(ys) - min(ys)) / 2.0 + 2.0)
        axis.imshow(image, extent=extent, origin="upper")
        axis.plot([xs[0], xs[2]], [ys[0], ys[2]], color="#00ffff", linewidth=1.2)
        axis.plot([xs[1], xs[2]], [ys[1], ys[2]], color="#ff00ff", linewidth=1.2)
        axis.scatter(xs[:2], ys[:2], c=["#00ffff", "#ff00ff"], s=30, edgecolors="black", linewidths=0.5)
        axis.scatter(xs[2], ys[2], c=SEVERITY_COLOURS[event["severity"]], marker="x", s=70, linewidths=2.0)
        axis.set(
            xlim=(centre_x - radius, centre_x + radius),
            ylim=(
                (centre_y + radius, centre_y - radius)
                if y_down
                else (centre_y - radius, centre_y + radius)
            ),
        )
        axis.set_title(
            f"V{event['vehicle_1_id']:04d}–V{event['vehicle_2_id']:04d}  "
            f"t={event['critical_time_seconds']:.3f}s\n"
            f"TTC={event['minimum_ttc_seconds']:.4f}s · {event['encounter_type']}",
            fontsize=9,
        )
        axis.set_xticks([])
        axis.set_yticks([])
    for axis in axes_flat[len(selected):]:
        axis.set_visible(False)
    figure.legend(
        handles=[
            Line2D([], [], marker="o", color="#00ffff", linestyle="", label="vehicle 1 at critical observation"),
            Line2D([], [], marker="o", color="#ff00ff", linestyle="", label="vehicle 2 at critical observation"),
            Line2D([], [], marker="x", color="#d7191c", linestyle="", label="predicted first body contact"),
        ],
        loc="lower center",
        ncol=3,
        fontsize=9,
    )
    figure.savefig(arguments.result_dir / "critical-event-geometry-montage.png", dpi=160)
    plt.close(figure)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

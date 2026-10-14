"""2026-09-08 technical-analysis draft report presentation.

This module deliberately contains presentation only.  All values and paths are
supplied by :mod:`report_artifacts`; no case, Run, or Songshan value is fixed in
the template.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import html
import math
from pathlib import Path
from typing import Any, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as font_manager  # noqa: E402
import matplotlib.patheffects as path_effects  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Polygon, Rectangle  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageEnhance  # noqa: E402


REPORT_VERSION = "technical-analysis-final-draft-2026-09-08-v2"
NAVY = "#17324d"
TEAL = "#218a9a"
BLUE = "#3b75a6"
ORANGE = "#d78935"
RED = "#c94f52"
GREEN = "#458b6b"
PURPLE = "#7965a8"
GRID = "#d9e0e5"
TEXT = "#26343f"
MUTED = "#657681"
CLASS_NAMES = {2: "小客車", 3: "機車", 5: "公車", 7: "貨車"}
CLASS_NAME_KEYS = {"car": "小客車", "motorcycle": "機車", "bus": "公車", "truck": "貨車"}
QA_NAMES = {"pending": "待審查", "needs_review": "需複核", "approved": "已核准", "rejected": "已排除"}
SEVERITY_NAMES = {"critical": "極高", "high": "高", "moderate": "中"}
METRICS = (
    ("TTC", "碰撞時間", "s", "越低越危險"),
    ("PET", "後侵入時間", "s", "越低越危險"),
    ("PPET", "預測後侵入時間", "s", "越低越危險"),
    ("TGAP", "時間車頭距", "s", "越低越危險"),
    ("SGAP", "空間間距", "m", "越低越危險"),
    ("DRAC", "避免碰撞所需減速度", "m/s²", "越高越危險"),
    ("MDRAC", "修正避撞所需減速度", "m/s²", "越高越危險"),
    ("BR", "煞車率", "m/s²", "越高越危險"),
)
METRIC_COMPUTED_APPLICABILITY = {
    "TTC": set(),
    "PET": {"computed", "overlapping_occupancy"},
    "PPET": {"computed", "predicted_occupancy_overlap"},
    "SGAP": {"computed"},
    "TGAP": {"computed"},
    "DRAC": {"computed"},
    "MDRAC": {"computed_finite_maximum"},
    "BR": {"computed"},
}
APPLICABILITY_NAMES = {
    "geometry_invalid": "衝突幾何不適用",
    "missing_participant": "缺少參與車輛",
    "missing_vehicle_length": "缺少車身長度",
    "insufficient_trajectory": "觀測軌跡不足",
    "missing_observed_arrival": "缺少實際到達時間",
    "insufficient_prediction": "預測資料不足",
    "not_applicable_no_follower_leader_relation": "非同向跟車關係",
    "follower_not_moving": "後車未移動",
    "source_sgap_not_applicable": "SGAP 不適用",
    "no_feasible_single_vehicle_deceleration": "無可行單車減速度",
    "collision_before_reaction_complete": "反應時間完成前已預測接觸",
    "no_feasible_delayed_deceleration": "延遲後無可行減速度",
}


def _configure_plotting() -> None:
    for path in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    ):
        if Path(path).is_file():
            font_manager.fontManager.addfont(path)
    plt.rcParams.update(
        {
            "font.family": "Noto Sans CJK TC",
            "axes.unicode_minus": False,
            "axes.titlesize": 14,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "text.color": TEXT,
            "axes.labelcolor": TEXT,
            "axes.edgecolor": GRID,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def _float(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fmt(value: Any, digits: int = 1, suffix: str = "") -> str:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(numeric):
        return "—"
    return f"{numeric:,.{digits}f}{suffix}"


def _timecode(seconds: Any, milliseconds: bool = True) -> str:
    value = max(0.0, _float(seconds))
    hours = int(value // 3600)
    minutes = int((value % 3600) // 60)
    if milliseconds:
        return f"{hours:02d}:{minutes:02d}:{value % 60:06.3f}"
    return f"{hours:02d}:{minutes:02d}:{int(value % 60):02d}"


def _analysis_summary(data: dict[str, Any], name: str) -> dict[str, Any]:
    return (data.get("analyses") or {}).get(name) or {}


def _traffic_summary(data: dict[str, Any]) -> dict[str, Any]:
    return _analysis_summary(data, "traffic")


def _conflict_summary(data: dict[str, Any]) -> dict[str, Any]:
    return _analysis_summary(data, "conflicts")


def _uses_predicted_collision_points(data: dict[str, Any]) -> bool:
    return data.get("conflict_point_mode") == "predicted_collision_position"


def _directions(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in (_traffic_summary(data).get("directions") or []) if row.get("key") != "unknown"]


def _direction_name(row: dict[str, Any]) -> str:
    label = row.get("label") or row.get("name")
    if label:
        return str(label).replace("畫面向上（up）", "上行").replace("畫面向下（down）", "下行")
    return "下行" if row.get("key") in {"down", "aerial_y_increasing"} else "上行"


def _figure_path(output_directory: Path, name: str) -> Path:
    path = output_directory / "figures" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _finish(fig: Any, path: Path, *, tight: bool = True) -> Path:
    fig.savefig(path, dpi=220, bbox_inches="tight" if tight else None, pad_inches=0.12)
    plt.close(fig)
    return path


def _empty_figure(title: str, path: Path, message: str = "目前沒有足夠資料") -> Path:
    fig, axis = plt.subplots(figsize=(7.0, 3.6))
    axis.axis("off")
    axis.set_title(title)
    axis.text(0.5, 0.46, message, ha="center", va="center", color=MUTED, fontsize=12)
    return _finish(fig, path)


def _aerial_image(data: dict[str, Any]) -> Image.Image | None:
    raw = data.get("aerial_image_path")
    if not raw:
        return None
    path = Path(str(raw))
    try:
        return Image.open(path).convert("RGB")
    except (OSError, ValueError):
        return None


def _cover(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "cover-aerial.jpg")
    image = _aerial_image(data)
    if image is None:
        image = Image.new("RGB", (912, 2520), "#eef2f5")
        draw = ImageDraw.Draw(image)
        draw.text((image.width / 2, image.height / 2), "鳥瞰影像未提供", fill="#657681", anchor="mm")
    image = ImageEnhance.Contrast(image).enhance(1.04)
    image.save(output, quality=93)
    return output


def _base_aerial_axis(data: dict[str, Any], figsize: tuple[float, float] = (5.4, 10.6)) -> tuple[Any, Any]:
    image = _aerial_image(data)
    calibration = data.get("calibration") or {}
    grid_m = _float(calibration.get("grid_meters"), 0.03)
    if image is not None:
        array = np.asarray(image)
        width_m = array.shape[1] * grid_m
        height_m = array.shape[0] * grid_m
    else:
        width_m = _float(calibration.get("aerial_grid_width"), 912) * grid_m
        height_m = _float(calibration.get("aerial_grid_height"), 2520) * grid_m
    fig, axis = plt.subplots(figsize=figsize)
    if image is not None:
        axis.imshow(np.asarray(image), extent=(0, width_m, height_m, 0), alpha=0.94)
    else:
        axis.set_facecolor("#eef2f5")
    axis.set_xlim(0, width_m)
    axis.set_ylim(height_m, 0)
    axis.set_aspect("equal")
    axis.set_xlabel("鳥瞰 X 座標  公尺")
    axis.set_ylabel("鳥瞰 Y 座標  公尺")
    return fig, axis


def _road_schematic(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "road-schematic.png")
    lanes = data.get("lanes") or []
    if not lanes:
        return _empty_figure("分析路段與偵測線位", output, "尚未設定交通幾何")
    all_points = [point for lane in lanes for point in ((lane.get("polygon") or {}).get("coordinates") or [[]])[0]]
    max_y = max((_float(point[1]) for point in all_points if len(point) >= 2), default=75.0)
    fig, axis = plt.subplots(figsize=(7.1, 3.8))
    axis.set_aspect("equal")
    for lane in lanes:
        coordinates = ((lane.get("polygon") or {}).get("coordinates") or [[]])[0]
        if len(coordinates) < 3:
            continue
        rotated = [(max_y - _float(point[1]), _float(point[0])) for point in coordinates]
        is_down = lane.get("direction_key") in {"down", "aerial_y_increasing"}
        fill = "#e8ecef" if is_down else "#dfe8ee"
        axis.add_patch(Polygon(rotated, closed=True, facecolor=fill, edgecolor="#8b99a3", linewidth=0.8))
        center = (lane.get("centerline") or {}).get("coordinates") or []
        if len(center) >= 2:
            xs = [max_y - _float(point[1]) for point in center]
            ys = [_float(point[0]) for point in center]
            axis.plot(xs, ys, linestyle=(0, (5, 5)), color="#7d8b94", linewidth=0.9)
            direction = -1 if is_down else 1
            midpoint = (min(xs) + max(xs)) / 2
            axis.add_patch(FancyArrowPatch((midpoint - 3 * direction, np.mean(ys)), (midpoint + 3 * direction, np.mean(ys)), arrowstyle="-|>", mutation_scale=12, linewidth=1.5, color=NAVY))
    styles = {"entry": (TEAL, "入口"), "exit": (ORANGE, "出口"), "counting": (RED, "計數")}
    for line in data.get("detection_lines") or []:
        coordinates = (line.get("line") or {}).get("coordinates") or []
        if len(coordinates) < 2:
            continue
        color, label = styles.get(line.get("line_type"), (PURPLE, str(line.get("line_type") or "線")))
        xs = [max_y - _float(point[1]) for point in coordinates]
        ys = [_float(point[0]) for point in coordinates]
        axis.plot(xs, ys, color=color, linewidth=2.2)
        axis.text(np.mean(xs), np.mean(ys), label, color=color, fontsize=7, fontweight="bold")
    axis.set_title("分析路段與偵測線位")
    axis.set_xlabel("路段縱向座標  公尺")
    axis.set_ylabel("橫向車道位置  公尺")
    axis.grid(False)
    for spine in axis.spines.values():
        spine.set_visible(False)
    return _finish(fig, output)


def _traffic_chart(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "traffic-volume-speed.png")
    rows = data.get("intervals") or []
    if not rows:
        return _empty_figure("全時段交通量與速度變化", output)
    x = np.arange(len(rows))
    volume = [_int(row.get("crossing_count")) for row in rows]
    speed = [_float(row.get("mean_speed_mps")) * 3.6 for row in rows]
    labels = [f"{int(_float(row.get('interval_start_seconds')) // 60):02d}" for row in rows]
    fig, axis = plt.subplots(figsize=(7.1, 4.1))
    axis.bar(x, volume, width=0.68, color=TEAL)
    axis.set_ylabel("每 5 分鐘穿越車輛  輛")
    axis.set_xlabel("影片時間  分鐘")
    axis.set_xticks(x, labels)
    axis.grid(axis="y", color=GRID, linewidth=0.7)
    second = axis.twinx()
    second.plot(x, speed, color=ORANGE, marker="o", linewidth=2, markersize=4.5)
    second.set_ylabel("平均速度  km/h")
    axis.legend(handles=[Rectangle((0, 0), 1, 1, color=TEAL, label="正式交通量"), Line2D([0], [0], color=ORANGE, marker="o", label="區間平均速度")], frameon=False, ncol=2, loc="upper left")
    axis.set_title("全時段交通量與速度變化")
    for spine in ("top", "right"):
        axis.spines[spine].set_visible(False)
    second.spines["top"].set_visible(False)
    return _finish(fig, output)


def _direction_chart(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "direction-operations.png")
    rows = _directions(data)
    if not rows:
        return _empty_figure("方向別交通量與運行速度", output)
    names = [_direction_name(row) for row in rows]
    crossings = [_int(row.get("crossing_count")) for row in rows]
    speeds = [_float(row.get("running_speed_mps") or row.get("mean_speed_mps")) * 3.6 for row in rows]
    x = np.arange(len(rows))
    fig, axis = plt.subplots(figsize=(7.0, 3.8))
    bars = axis.bar(x, crossings, width=0.5, color=TEAL)
    axis.set_xticks(x, names)
    axis.set_ylabel("正式交通量  輛")
    axis.set_title("方向別交通量與運行速度")
    axis.grid(axis="y", color=GRID, linewidth=0.7)
    for bar, value in zip(bars, crossings):
        axis.text(bar.get_x() + bar.get_width() / 2, value, str(value), ha="center", va="bottom", fontsize=9)
    second = axis.twinx()
    second.plot(x, speeds, color=ORANGE, linewidth=2.2, marker="o", markersize=6)
    second.set_ylabel("運行速度  km/h")
    for index, value in enumerate(speeds):
        second.text(index, value, f"{value:.1f}", ha="center", va="bottom", fontsize=9, color=ORANGE)
    axis.legend(handles=[Rectangle((0, 0), 1, 1, color=TEAL, label="正式交通量"), Line2D([0], [0], color=ORANGE, marker="o", label="運行速度")], frameon=False, ncol=2, loc="upper left")
    return _finish(fig, output)


def _classes_chart(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "vehicle-classes.png")
    rows = _traffic_summary(data).get("classes") or data.get("vehicle_classes") or []
    if not rows:
        return _empty_figure("車種組成", output)
    parsed = []
    total = sum(_int(row.get("count", row.get("total"))) for row in rows) or 1
    for row in rows:
        count = _int(row.get("count", row.get("total")))
        name = CLASS_NAME_KEYS.get(str(row.get("name")), CLASS_NAMES.get(_int(row.get("class_id")), str(row.get("name") or row.get("class_id") or "其他")))
        parsed.append((name, count, _float(row.get("share"), count / total) * 100))
    parsed.reverse()
    fig, axis = plt.subplots(figsize=(7.0, 3.3))
    bars = axis.barh([row[0] for row in parsed], [row[1] for row in parsed], color=[PURPLE, BLUE, ORANGE, TEAL][: len(parsed)])
    for bar, (_, count, share) in zip(bars, parsed):
        axis.text(bar.get_width() + max(1, total * 0.01), bar.get_y() + bar.get_height() / 2, f"{count}  {share:.1f}%", va="center", fontsize=9)
    axis.set_xlabel("有效軌跡數  條")
    axis.set_title("車種組成")
    axis.grid(axis="x", color=GRID, linewidth=0.7)
    for spine in ("top", "right", "left"):
        axis.spines[spine].set_visible(False)
    return _finish(fig, output)


def _trajectories(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "vehicle-trajectories.png")
    groups: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for row in data.get("trajectory_samples") or []:
        groups[_int(row.get("vehicle_id"))].append((_float(row.get("aerial_x_m")), _float(row.get("aerial_y_m"))))
    fig, axis = _base_aerial_axis(data)
    for points in groups.values():
        if len(points) < 2:
            continue
        color = TEAL if points[-1][1] >= points[0][1] else ORANGE
        axis.plot([point[0] for point in points], [point[1] for point in points], color=color, alpha=0.16, linewidth=0.55)
    axis.legend(handles=[Line2D([0], [0], color=TEAL, linewidth=2, label="下行軌跡"), Line2D([0], [0], color=ORANGE, linewidth=2, label="上行軌跡")], loc="upper right", frameon=True, framealpha=0.88)
    axis.set_title(f"{len(groups):,} 條有效車輛軌跡鳥瞰分布")
    return _finish(fig, output)


def _spatial_speed(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "spatial-speed.png")
    rows = [row for row in data.get("spatial_cells") or [] if row.get("mean_speed_distance_weighted_mps") is not None]
    fig, axis = _base_aerial_axis(data)
    if rows:
        values = [_float(row.get("mean_speed_distance_weighted_mps")) * 3.6 for row in rows]
        low, high = np.percentile(values, 5), np.percentile(values, 95)
        if high <= low:
            high = low + 1
        norm = matplotlib.colors.Normalize(vmin=low, vmax=high)
        cmap = matplotlib.colormaps["viridis"]
        cell_size = _float(_traffic_summary(data).get("spatial", {}).get("cell_size_m"), 5.0)
        for row, value in zip(rows, values):
            x = _float(row.get("cell_x")) * cell_size
            y = _float(row.get("cell_y")) * cell_size
            axis.add_patch(Rectangle((x, y), cell_size, cell_size, facecolor=cmap(norm(value)), edgecolor="white", linewidth=0.25, alpha=0.62))
        colorbar = fig.colorbar(matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap), ax=axis, fraction=0.047, pad=0.03)
        colorbar.set_label("距離加權速度  km/h")
    else:
        axis.text(0.5, 0.5, "目前沒有足夠空間速度資料", transform=axis.transAxes, ha="center", va="center", color=MUTED)
    axis.set_title("距離正規化速度空間分布")
    return _finish(fig, output)


def _conflict_funnel(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "conflict-funnel.png")
    totals = data.get("conflict_totals") or {}
    labels = (
        ["TTC 候選", "有預測接觸點", "人工排除", "目前候選"]
        if _uses_predicted_collision_points(data)
        else ["TTC 候選", "幾何驗證通過", "人工排除", "目前有效"]
    )
    values = [_int(totals.get("candidate_total")), _int(totals.get("geometry_valid_total")), _int(totals.get("rejected_valid_total")), _int(totals.get("effective_total"))]
    fig, axis = plt.subplots(figsize=(7.0, 3.7))
    bars = axis.barh(np.arange(4), values, color=[NAVY, BLUE, RED, GREEN], height=0.58)
    axis.set_yticks(np.arange(4), labels)
    axis.invert_yaxis()
    axis.set_xlabel("事件數  件")
    axis.set_title("安全衝突篩選流程")
    axis.grid(axis="x", color=GRID, linewidth=0.7)
    maximum = max(values + [1])
    for bar, value in zip(bars, values):
        axis.text(value + maximum * 0.018, bar.get_y() + bar.get_height() / 2, str(value), va="center", fontsize=11, fontweight="bold")
    axis.set_xlim(0, maximum * 1.18)
    return _finish(fig, output)


def _conflict_timeline(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "conflict-timeline.png")
    events = data.get("events") or []
    effective = data.get("effective_events") or []
    duration = max(_float((data.get("context") or {}).get("duration_seconds")), max((_float(row.get("critical_time_seconds")) for row in events), default=0))
    starts = np.arange(0, max(300, math.ceil(duration / 300) * 300), 300)
    x = np.arange(len(starts))
    fig, axis = plt.subplots(figsize=(7.1, 4.2))
    bottom = np.zeros(len(starts))
    for severity, color in (("critical", RED), ("high", ORANGE), ("moderate", BLUE)):
        values = np.asarray([sum(start <= _float(row.get("critical_time_seconds")) < start + 300 and row.get("severity") == severity for row in events) for start in starts])
        axis.bar(x, values, bottom=bottom, width=0.68, color=color, label=f"{SEVERITY_NAMES[severity]}候選")
        bottom += values
    effective_values = [sum(start <= _float(row.get("critical_time_seconds")) < start + 300 for row in effective) for start in starts]
    current_label = "目前候選" if _uses_predicted_collision_points(data) else "目前有效"
    axis.plot(x, effective_values, color=GREEN, linewidth=2.2, marker="o", label=current_label)
    axis.set_xticks(x, [f"{int(start // 60):02d}" for start in starts])
    axis.set_xlabel("影片時間  分鐘")
    axis.set_ylabel("每 5 分鐘事件數  件")
    axis.set_title(f"TTC 候選與{current_label}事件時段分布")
    axis.legend(frameon=False, ncol=4, loc="upper left")
    axis.grid(axis="y", color=GRID, linewidth=0.7)
    return _finish(fig, output)


def _conflict_birdseye(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "conflict-birdseye.png")
    fig, axis = _base_aerial_axis(data)
    colors = {"critical": RED, "high": ORANGE, "moderate": BLUE}
    markers = {"critical": "o", "high": "s", "moderate": "^"}
    displayed_events = data.get("main_events") or data.get("effective_events") or []
    for index, event in enumerate(displayed_events, 1):
        for samples in (event.get("participant_tracks") or {}).values():
            if len(samples) < 2:
                continue
            xs = [_float(sample.get("x")) for sample in samples]
            ys = [_float(sample.get("y")) for sample in samples]
            axis.plot(xs, ys, color=TEAL if ys[-1] >= ys[0] else ORANGE, alpha=0.55, linewidth=1, zorder=3)
        point = event.get("conflict_point") or {}
        if point.get("valid") is False or point.get("x") is None or point.get("y") is None:
            continue
        severity = event.get("severity") or "moderate"
        x, y = _float(point.get("x")), _float(point.get("y"))
        axis.scatter([x], [y], s=96, color=colors.get(severity, BLUE), marker=markers.get(severity, "o"), edgecolors="white", linewidths=1.4, zorder=5)
        label = axis.text(x, y, str(index), ha="center", va="center", fontsize=7.5, fontweight="bold", color="white", zorder=6)
        label.set_path_effects([path_effects.withStroke(linewidth=0.8, foreground=colors.get(severity, BLUE))])
    axis.set_title(
        "主要候選事件軌跡與預測 conflict point"
        if _uses_predicted_collision_points(data)
        else "有效衝突事件軌跡與 conflict point"
    )
    return _finish(fig, output)


def _metric_series(data: dict[str, Any], code: str) -> list[float]:
    values = []
    for value in (data.get("metric_values") or {}).get(code, []):
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(numeric):
            values.append(numeric)
    return values


def _metric_distributions(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "safety-metric-distributions.png")
    groups = (
        (("TTC", "PET", "PPET", "TGAP"), "時間類指標", "秒"),
        (("SGAP",), "距離類指標", "公尺"),
        (("DRAC", "MDRAC", "BR"), "減速度類指標", "m/s²"),
    )
    fig, axes = plt.subplots(3, 1, figsize=(7.1, 5.25), gridspec_kw={"height_ratios": [1.35, 0.8, 1.15]})
    palette = [BLUE, TEAL, PURPLE, ORANGE]
    has_values = False
    for axis, (codes, title, unit) in zip(axes, groups):
        series = [(code, _metric_series(data, code)) for code in codes]
        series = [(code, values) for code, values in series if values]
        if not series:
            axis.text(0.5, 0.5, "目前沒有可用事件值", transform=axis.transAxes, ha="center", va="center", color=MUTED)
            axis.set_axis_off()
            continue
        has_values = True
        boxes = axis.boxplot(
            [values for _, values in series],
            orientation="horizontal",
            whis=(5, 95),
            showfliers=False,
            patch_artist=True,
            widths=0.55,
        )
        for patch, color in zip(boxes["boxes"], palette):
            patch.set_facecolor(color)
            patch.set_alpha(0.72)
        for median in boxes["medians"]:
            median.set_color(NAVY)
            median.set_linewidth(1.5)
        axis.set_yticks(range(1, len(series) + 1), [f"{code}  n={len(values)}" for code, values in series])
        axis.set_xlabel(unit)
        axis.set_title(title, loc="left", fontsize=10.5)
        axis.grid(axis="x", color=GRID, linewidth=0.7)
        axis.spines[["top", "right"]].set_visible(False)
    if not has_values:
        plt.close(fig)
        return _empty_figure("八項替代安全指標事件值分布", output)
    fig.suptitle("八項替代安全指標事件值分布", fontsize=13, fontweight="bold", y=0.995)
    fig.tight_layout(rect=(0, 0, 1, 0.975), h_pad=0.8)
    return _finish(fig, output)


def _tolerance(data: dict[str, Any], output_directory: Path) -> Path:
    output = _figure_path(output_directory, "tolerance-sensitivity.png")
    if _uses_predicted_collision_points(data):
        totals = data.get("conflict_totals") or {}
        candidate = _int(totals.get("candidate_total"))
        available = _int(totals.get("geometry_valid_total"))
        values = [available, max(0, candidate - available)]
        fig, axis = plt.subplots(figsize=(7.0, 3.7))
        bars = axis.bar(["有預測接觸點", "缺少預測接觸點"], values, color=[TEAL, GRID], width=0.58)
        axis.set_ylabel("事件數  件")
        axis.set_title("Conflict point 點位可用性")
        for bar, value in zip(bars, values):
            axis.text(bar.get_x() + bar.get_width() / 2, value, str(value), ha="center", va="bottom", fontsize=11, fontweight="bold")
        axis.grid(axis="y", color=GRID, linewidth=0.7)
        return _finish(fig, output)
    geometry = _conflict_summary(data).get("conflict_point_geometry") or {}
    rows = geometry.get("sensitivity") or []
    if not rows:
        tolerance = _float((data.get("conflict_run") or {}).get("parameters", {}).get("conflict_point_tolerance_m"), 1.0)
        rows = [{"tolerance_m": tolerance, "accepted_count": _int((data.get("conflict_totals") or {}).get("geometry_valid_total"))}]
    fig, axis = plt.subplots(figsize=(7.0, 3.7))
    x = np.arange(len(rows))
    values = [_int(row.get("accepted_count")) for row in rows]
    bars = axis.bar(x, values, color=[BLUE, TEAL, NAVY][: len(rows)], width=0.58)
    axis.set_xticks(x, [f"{_float(row.get('tolerance_m')):.2f} m" for row in rows])
    axis.set_ylabel("幾何驗證通過事件  件")
    axis.set_xlabel("Conflict point 空間容許值")
    axis.set_title("Conflict point 容許值敏感度")
    for bar, value in zip(bars, values):
        axis.text(bar.get_x() + bar.get_width() / 2, value, str(value), ha="center", va="bottom", fontsize=11, fontweight="bold")
    axis.grid(axis="y", color=GRID, linewidth=0.7)
    return _finish(fig, output)


def generate_figures(data: dict[str, Any], output_directory: Path) -> list[Path]:
    _configure_plotting()
    # v1 exposed a TTC-only chart. Remove that derived file when regenerating
    # in-place so the report Artifact set cannot retain an obsolete 9th metric
    # view beside the v2 eight-metric distribution figure.
    obsolete_ttc_figure = output_directory / "figures" / "ttc-distribution.png"
    if obsolete_ttc_figure.is_file():
        obsolete_ttc_figure.unlink()
    paths = [_cover(data, output_directory)]
    for builder in (_road_schematic, _traffic_chart, _direction_chart, _classes_chart, _trajectories, _spatial_speed, _conflict_funnel, _conflict_timeline, _conflict_birdseye, _metric_distributions, _tolerance):
        paths.append(builder(data, output_directory))
    return paths


def _escape(value: Any) -> str:
    return html.escape(str(value if value not in (None, "") else "—"))


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]], classes: str = "") -> str:
    head = "".join(f"<th>{_escape(value)}</th>" for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{_escape(value)}</td>" for value in row) + "</tr>" for row in rows)
    return f'<table class="{classes}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _figure(figures: dict[str, Path], name: str, caption: str, css: str = "") -> str:
    if name not in figures:
        return ""
    # LibreOffice's HTML importer treats the HTML width as the authoritative
    # layout size. Keep it explicit so figures stay with their chapter instead
    # of being pushed onto an otherwise empty following page.
    width = 130 if css == "cover-image" else 220 if css == "portrait" else 420
    return f'<figure class="{css}"><img width="{width}" src="figures/{html.escape(name)}" alt="{html.escape(caption)}"><figcaption>{html.escape(caption)}</figcaption></figure>'


def _page(content: str, css: str = "") -> str:
    page_break = "" if css == "first" else '<div style="page-break-before:always"></div>'
    return f'{page_break}<section class="report-page {css}">{content}</section>'


def _metric_unavailable_text(
    data: dict[str, Any], code: str, candidate_total: int, available_total: int
) -> str:
    unavailable_total = max(0, candidate_total - available_total)
    if unavailable_total == 0:
        return "無"
    summary = _analysis_summary(data, code.lower())
    counts = summary.get("event_applicability_counts") or summary.get("applicability_counts") or {}
    computed = METRIC_COMPUTED_APPLICABILITY.get(code, set())
    reasons = [
        f"{APPLICABILITY_NAMES.get(str(key), str(key))} {_int(value):,} 件"
        for key, value in counts.items()
        if key not in computed and _int(value) > 0
    ]
    return "；".join(reasons) if reasons else f"未產生數值 {unavailable_total:,} 件"


def build_html(data: dict[str, Any], figure_paths: Sequence[Path], output: Path) -> None:
    context = data.get("context") or {}
    traffic = _traffic_summary(data)
    conflict = _conflict_summary(data)
    totals = data.get("conflict_totals") or {}
    figures = {path.name: path for path in figure_paths}
    site = str(context.get("site_name") or "未命名調查地點")
    project = str(context.get("project_name") or context.get("source_filename") or "未命名專案")
    source = str(context.get("source_filename") or context.get("video_metadata", {}).get("original_filename") or project)
    duration = _float(context.get("duration_seconds"))
    track_count = _int((traffic.get("volume") or {}).get("track_count"), sum(_int(row.get("total")) for row in data.get("vehicle_classes") or []))
    crossing_count = _int((traffic.get("volume") or {}).get("crossing_count"))
    running = traffic.get("running_speed_mps") or traffic.get("speed_mps") or {}
    running_kmh = _float(running.get("mean") or running.get("space_mean")) * 3.6
    effective_count = _int((traffic.get("volume") or {}).get("effective_count"))
    running_track_count = _int(running.get("running_track_count") or running.get("count"))
    candidate = _int(totals.get("candidate_total"))
    geometry_valid = _int(totals.get("geometry_valid_total"))
    rejected = _int(totals.get("rejected_valid_total"))
    effective = _int(totals.get("effective_total"))
    predicted_points = _uses_predicted_collision_points(data)
    main_events = data.get("main_events") or data.get("effective_events") or []
    main_count = len(main_events)
    qa = totals.get("effective_qa") or {}
    severity = totals.get("effective_severity") or {}
    traffic_version = _int((data.get("traffic_run") or {}).get("version") or traffic.get("version"))
    conflict_version = _int((data.get("conflict_run") or {}).get("version") or conflict.get("version"))
    ttc_version = _int((data.get("ttc_run") or {}).get("version") or _analysis_summary(data, "ttc").get("version"))
    generated = str(data.get("generated_at") or datetime.now().astimezone().isoformat())
    try:
        report_date = datetime.fromisoformat(generated).strftime("%Y 年 %m 月 %d 日")
    except ValueError:
        report_date = generated[:10]
    tolerance = _float((data.get("conflict_run") or {}).get("parameters", {}).get("conflict_point_tolerance_m"), 1.0)
    survey_date = context.get("survey_date")
    captured_at = context.get("captured_at")
    survey_text = _escape(survey_date or (str(captured_at)[:10] if captured_at else "未登錄，本報告不推定實際拍攝日期"))
    classes = traffic.get("classes") or data.get("vehicle_classes") or []
    total_classes = sum(_int(row.get("count", row.get("total"))) for row in classes) or 1
    class_rows = []
    for row in classes:
        count = _int(row.get("count", row.get("total")))
        class_rows.append([CLASS_NAME_KEYS.get(str(row.get("name")), CLASS_NAMES.get(_int(row.get("class_id")), row.get("name") or "其他")), f"{count:,}", f"{_float(row.get('share'), count / total_classes) * 100:.1f}%"])
    direction_rows = [[_direction_name(row), f"{_int(row.get('crossing_count')):,}", f"{_int(row.get('track_count')):,}", _fmt(_float(row.get("running_speed_mps") or row.get("mean_speed_mps")) * 3.6, 1, " km/h"), f"{_int(row.get('eligible_trip_count')):,}"] for row in _directions(data)]
    event_rows = []
    for index, event in enumerate(main_events, 1):
        point = event.get("conflict_point") or {}
        final_value = (
            f"{_fmt(point.get('x'), 2)} / {_fmt(point.get('y'), 2)}"
            if predicted_points
            else _fmt(point.get("path_separation_m"), 3)
        )
        event_rows.append([index, event.get("short_id") or str(event.get("id"))[:12], _timecode(event.get("critical_time_seconds"), False), " / ".join(f"V{_int(value):04d}" for value in event.get("vehicle_ids") or []), _fmt(event.get("ttc_seconds"), 3), SEVERITY_NAMES.get(event.get("severity"), event.get("severity")), QA_NAMES.get(event.get("qa_status"), event.get("qa_status")), final_value])
    rejected_rows = []
    for event in data.get("valid_events") or []:
        if event.get("qa_status") != "rejected":
            continue
        point = event.get("conflict_point") or {}
        rejected_rows.append([event.get("short_id") or str(event.get("id"))[:12], _timecode(event.get("critical_time_seconds"), False), " / ".join(f"V{_int(value):04d}" for value in event.get("vehicle_ids") or []), _fmt(event.get("ttc_seconds"), 3), SEVERITY_NAMES.get(event.get("severity"), event.get("severity")), _fmt(point.get("path_separation_m"), 3), event.get("review_note") or "未登錄"])
    metric_counts = {str(row.get("code")): _int(row.get("total")) for row in data.get("metric_value_counts") or []}
    metric_summary_rows = []
    metric_applicability_rows = []
    for code, name, unit, danger in METRICS:
        values = _metric_series(data, code)
        available = metric_counts.get(code, len(values))
        metric_summary_rows.append(
            [
                f"{code} ({unit})",
                f"{available:,} / {candidate:,}",
                _fmt(min(values), 3) if values else "—",
                _fmt(np.median(values), 3) if values else "—",
                _fmt(np.mean(values), 3) if values else "—",
                _fmt(np.percentile(values, 85), 3) if values else "—",
                _fmt(max(values), 3) if values else "—",
            ]
        )
        metric_applicability_rows.append(
            [
                f"{code} ({unit})",
                name,
                f"{available:,} / {candidate:,}",
                danger,
                _metric_unavailable_text(data, code, candidate, available),
            ]
        )
    metric_coverage_text = "、".join(
        f"{code} {metric_counts.get(code, len(_metric_series(data, code))):,} 件"
        for code, _name, _unit, _danger in METRICS
    )
    title = f"{site}交通運行與安全衝突分析報告"
    cover_subtitle = f"{site}空拍影片"
    point_stage_label = "有預測接觸點" if predicted_points else "幾何驗證通過"
    current_event_label = "目前候選" if predicted_points else "目前有效"
    point_definition = (
        "後臺 OBB 軌跡預測的首次車身接觸位置"
        if predicted_points
        else f"兩條觀測軌跡在 {tolerance:.2f} m 內到達共同位置"
    )
    if predicted_points:
        summary_conflict_text = (
            f"安全分析產生 {candidate:,} 件 TTC 候選，且 {geometry_valid:,} 件具有後臺發布的 OBB "
            f"預測接觸位置；其中 {rejected:,} 件經人工排除，目前保留 {effective:,} 件候選供查閱。"
        )
        conflict_method_text = (
            "安全分析以兩車校正後軌跡與車身 OBB 預測首次接觸時間及位置。圖上的 conflict point "
            "直接讀取後臺發布的預測接觸座標，不以觀測軌跡最近點替代，也不在報告端翻轉或平移。"
        )
    else:
        summary_conflict_text = (
            f"安全分析產生 {candidate:,} 件 TTC 候選；{geometry_valid:,} 件通過兩車觀測軌跡共同到達位置的幾何驗證，"
            f"其中 {rejected:,} 件經人工排除，因此目前顯示 {effective:,} 個有效 conflict point。"
        )
        conflict_method_text = (
            f"安全分析先產生低 TTC 候選，再檢查兩位參與車輛的有限觀測軌跡是否在 {tolerance:.2f} m "
            "空間容許值內到達共同位置。"
        )
    conflict_stage_rows = [
        ["TTC 候選", candidate, "符合版本化 TTC 候選條件"],
        [point_stage_label, geometry_valid, point_definition],
        ["人工排除", rejected, f"保留候選與審查紀錄，不列入{current_event_label}"],
        [current_event_label, effective, f"{point_stage_label}且未被人工排除"],
    ]
    if predicted_points:
        point_page_heading = "Conflict point 點位可用性"
        point_page_caption = "圖 10　Conflict point 預測接觸點位可用性"
        point_page_text = (
            "本版 conflict point 是後臺 OBB TTC 分析發布的預測首次接觸位置；報告只讀取該座標，"
            "不再以觀測軌跡最近點替代。這個點仍須配合影片與人工 QA，不能單獨視為實際碰撞。"
        )
        event_intro = f"下表列出 TTC 最低的 {main_count:,} 件主要候選。碰撞點欄為後臺發布的鳥瞰 X/Y 公尺座標。"
        event_final_header = "碰撞點 X/Y m"
        conclusion_conflict = (
            f"安全分析共形成 {candidate:,} 件 TTC 候選，其中 {geometry_valid:,} 件具有 OBB 預測接觸位置；"
            f"扣除 {rejected:,} 件人工排除後，目前保留 {effective:,} 件候選供人工審查。"
        )
    else:
        point_page_heading = "Conflict point 容許值敏感度"
        point_page_caption = "圖 10　Conflict point 空間容許值敏感度"
        point_page_text = f"目前採用 {tolerance:.2f} m 空間容許值。容許值是分析參數，仍須與 tracking 及座標轉換誤差一併解讀。"
        event_intro = "下表列出目前有效 conflict point。路徑差為兩條有限觀測軌跡在所選共同位置的距離。"
        event_final_header = "路徑差 m"
        conclusion_conflict = (
            f"安全分析由 {candidate:,} 件 TTC 候選縮減為 {geometry_valid:,} 件幾何驗證通過事件，"
            f"再扣除 {rejected:,} 件人工排除，得到 {effective:,} 個目前有效 conflict point。"
        )

    pages = []
    pages.append(_page(f'<div class="cover"><h1>{_escape(title)}</h1><h2>{_escape(cover_subtitle)}</h2><p class="draft">技術分析草案　待人工核准</p>{_figure(figures, "cover-aerial.jpg", f"{site}校正鳥瞰底圖", "cover-image")}<p>資料版本　交通分析第 {traffic_version or "—"} 版　安全衝突第 {conflict_version or "—"} 版<br>報告日期　{_escape(report_date)}<br>觀測長度　{_timecode(duration)}</p></div>', "first"))
    pages.append(_page(f'<h1>報告摘要</h1><p>本報告彙整{_escape(site)}「{_escape(source)}」的交通運行與安全衝突分析。觀測資料包含 {track_count:,} 條合併車輛軌跡，其中 {effective_count:,} 條符合有效交通量資格；正式計數線共記錄 {crossing_count:,} 輛穿越車輛。{summary_conflict_text} 本次已讀取八項替代安全指標：{metric_coverage_text}。</p><p>{current_event_label}事件中，{_int(qa.get("pending")):,} 件待審查、{_int(qa.get("needs_review")):,} 件需複核、{_int(qa.get("approved")):,} 件已核准。報告維持技術草案；未核准事件不能直接解讀為已核定事故風險。</p>{_table(["分析項目", "結果", "解讀"], [["觀測長度", _timecode(duration), "單一影片"], ["正式交通量", f"{crossing_count:,} 輛", "計數線穿越量"], ["有效交通量", f"{effective_count:,} 條軌跡", "方向性 Y 推進至少道路長度四分之一"], ["運行空間平均速度", _fmt(running_kmh, 1, " km/h"), f"{running_track_count:,} 條有可分類 RUN 時間的有效軌跡"], ["TTC 候選", f"{candidate:,} 件", "低 TTC 候選"], [point_stage_label, f"{geometry_valid:,} 件", point_definition], ["人工排除", f"{rejected:,} 件", "保留原始候選供稽核"], [current_event_label, f"{effective:,} 件", f"{point_stage_label}且未排除"]])}<h2>主要發現</h2><ul><li>正式交通量與有效交通量採不同規則，前者由計數線穿越計算，後者由合格合併軌跡計算。</li><li>{candidate:,} 件 TTC 候選中有 {geometry_valid:,} 件可取得報告所採用的 conflict point。</li><li>{current_event_label}事件分級：極高 {_int(severity.get("critical")):,} 件、高 {_int(severity.get("high")):,} 件、中 {_int(severity.get("moderate")):,} 件。</li><li>Conflict point 必須連同影像追蹤、座標轉換、車身模型與人工 QA 解讀。</li></ul>'))
    calibration = data.get("calibration") or {}
    pages.append(_page(f'<h1>1 地點資料</h1><p>分析地點為{_escape(site)}，道路型態為 {_escape(context.get("road_type") or "未登錄")}。本報告依目前有效的鳥瞰座標、交通幾何與分析區域呈現結果。</p>{_table(["項目", "內容"], [["地點名稱", site], ["道路型態", context.get("road_type") or "未登錄"], ["分析用途", context.get("data_purpose") or "交通運行與替代安全指標分析"], ["座標系統", "鳥瞰公尺座標"], ["空間網格", _fmt(calibration.get("grid_meters"), 3, " m/pixel")], ["交通幾何", f"{len(data.get('detection_lines') or []):,} 條偵測線、{len(data.get('lanes') or []):,} 個車道"]])}{_figure(figures, "road-schematic.png", f"圖 1　{site}分析路段與偵測線位示意圖")}<h1>2 調查日期</h1><p>{survey_text}</p>'))
    pages.append(_page(f'<h1>3 觀測時段</h1><p>交通統計採影片實際時間軸，有效分析長度為 {_timecode(duration)}，圖表以每 5 分鐘彙整。</p><p class="note">觀測時段優先使用建立影片時登錄的日期與時間；未登錄時只呈現影片實際長度，不由報告程式臆測日期。</p><h1>4 影片資訊</h1>{_table(["欄位", "內容"], [["原始檔名", source], ["解析度", f"{_int(context.get('width') or context.get('video_width'))} × {_int(context.get('height') or context.get('video_height'))}"], ["影格率", _fmt(context.get("fps"), 3, " fps")], ["影格數", f"{_int(context.get('frame_count')):,}"], ["影片長度", _timecode(duration)], ["檔案大小", _fmt(_float(context.get("size_bytes")) / 1_000_000_000, 2, " GB")], ["資料時間來源", context.get("time_source") or "未登錄"]])}'))
    pages.append(_page(f'<h1>5 交通量</h1><p>正式交通量以計數線穿越事件計算，共 {crossing_count:,} 輛；有效交通量為 {effective_count:,} 條符合方向性道路進度規則的合併軌跡，未要求軌跡必須穿越入口線或出口線。</p>{_figure(figures, "traffic-volume-speed.png", "圖 2　每 5 分鐘正式交通量與區間平均速度")}'))
    pages.append(_page(f'<h2>方向別交通運行</h2>{_figure(figures, "direction-operations.png", "圖 3　方向別正式交通量與運行速度")}{_table(["方向", "正式交通量", "有效軌跡", "運行速度", "合格旅次"], direction_rows)}'))
    pages.append(_page(f'<h1>6 車種</h1><p>車種統計以有效軌跡的主要分類彙整；此分布反映追蹤資料，不等同正式計數線的分類交通量。</p>{_figure(figures, "vehicle-classes.png", "圖 4　有效軌跡車種組成")}{_table(["車種", "有效軌跡", "比例"], class_rows)}'))
    pages.append(_page(f'<h1>7 車輛軌跡</h1><p>本次影片形成 {track_count:,} 條有效車輛軌跡，並依主要行進方向區分上行與下行。靠近分析區邊界的短軌跡仍須配合影片判讀；線條密度不代表正式交通量。</p>{_figure(figures, "vehicle-trajectories.png", f"圖 5　{track_count:,} 條有效車輛軌跡鳥瞰分布", "portrait")}'))
    pages.append(_page(f'<h2>速度空間分布</h2><p>速度空間圖以網格彙整，採行駛距離加權速度，避免慢車或停止車輛因停留時間較長而過度支配結果。未著色區域表示沒有足夠樣本。</p>{_figure(figures, "spatial-speed.png", "圖 6　距離正規化速度空間分布", "portrait")}<p class="note">顏色由深紫至黃綠表示由較低至較高的距離加權速度；色帶單位為 km/h。</p>'))
    pages.append(_page(f'<h1>8 安全衝突</h1><p>{conflict_method_text}{candidate:,} 件 TTC 候選中有 {geometry_valid:,} 件具備報告採用的 conflict point；{rejected:,} 件經人工排除，{current_event_label}事件為 {effective:,} 件。</p>{_figure(figures, "conflict-funnel.png", f"圖 7　TTC 候選至{current_event_label}事件的流程")}{_table(["階段", "事件數", "定義"], conflict_stage_rows)}'))
    pages.append(_page(f'<h2>衝突時段分布</h2>{_figure(figures, "conflict-timeline.png", f"圖 8　每 5 分鐘 TTC 候選與{current_event_label}事件")}<p>TTC 候選高峰不能直接視為已確認的衝突高峰；所有候選仍須配合影片、軌跡及人工 QA。</p>'))
    pages.append(_page(f'<h2>鳥瞰衝突分布</h2>{_figure(figures, "conflict-birdseye.png", f"圖 9　{main_count:,} 件主要事件軌跡與 conflict point 鳥瞰分布", "portrait")}<p>圖中編號對應第 11 節事件表。空間集中只描述本次影片資料，不代表全年事故分布。</p>'))
    pages.append(_page(f'<h1>9 替代安全指標</h1><p>下表彙整與本次 Conflict v{conflict_version or "—"} 綁定之八項成功分析版本。各指標的事件母數、單位與危險方向不同，數值不可直接跨指標比較；空值也不代表零。</p>{_table(["指標", "有數值", "最小值", "中位數", "平均值", "P85", "最大值"], metric_summary_rows, "compact metric-summary")}<p class="note">P85 表示 85% 的可用事件值不高於該數值；判讀時仍須依各指標的危險方向與適用條件。</p>'))
    pages.append(_page(f'<h2>{point_page_heading}</h2>{_figure(figures, "tolerance-sensitivity.png", point_page_caption)}<p>{point_page_text}</p>'))
    pages.append(_page(f'<h2>替代安全指標分布</h2>{_figure(figures, "safety-metric-distributions.png", "圖 11　八項替代安全指標事件值分布")}<p class="note">盒體表示第 25 至第 75 百分位，中線為中位數，鬚線表示第 5 至第 95 百分位；極端值仍保留於上一頁的最小值與最大值。</p>'))
    pages.append(_page(f'<h1>10 安全指標適用性與計算依據</h1><p>時間類指標包含 TTC、PET、PPET 與 TGAP；SGAP 表示車身間的空間間距；DRAC、MDRAC 與 BR 描述避免接觸所需或實際觀測的減速度。以下母數與無數值原因均來自各自綁定的成功分析版本。</p>{_table(["指標", "中文名稱", "有數值", "危險方向", "無數值原因"], metric_applicability_rows, "compact metric-applicability")}<p class="note">TTC、PET、PPET、TGAP 與 SGAP 越低通常表示接近程度越高；DRAC、MDRAC 與 BR 越高表示所需或實際減速度越大。所有結果仍須配合事件影片、軌跡及人工 QA。</p>'))
    pages.append(_page(f'<h1>11 主要衝突事件</h1><p>{event_intro}</p>{_table(["圖號", "事件", "影片時間", "車輛", "TTC s", "分級", "QA", event_final_header], event_rows, "compact")}'))
    pages.append(_page(f'<h2>人工排除事件</h2><p>排除不會刪除 TTC 候選，而是保留於不可變分析版本及審查紀錄中，並排除於目前有效事件統計。</p>{_table(["事件", "影片時間", "車輛", "TTC s", "分級", "路徑差 m", "審查備註"], rejected_rows, "compact")}<h2>QA 狀態與後續流程</h2>{_table(["狀態", "意義", "後續動作"], [["待審查", "尚未完成人工第一輪判讀", "檢視事件影片、兩車軌跡及 conflict point"], ["需複核", "證據不足或第一輪無法定案", "由第二位審查者補充檢查並記錄理由"], ["已排除", "不列入目前有效與正式結果", "保留候選、版本及審查紀錄"], ["已核准", "人工確認可列入正式分析", "納入核准事件統計"]])}'))
    pages.append(_page(f'<h1>12 限制與結論</h1><h2>分析限制</h2><ul><li>本報告只涵蓋一支影片，不能推估日、月或年度事故頻率。</li><li>軌跡位置會受到影像辨識、追蹤、插值及鳥瞰座標轉換誤差影響。</li><li>Conflict point 與 TTC 是不同的分析輸出，不能用其中一項取代另一項。</li><li>替代安全指標的適用條件不同；空值不能改填為零。</li><li>未核准事件必須完成影片與軌跡人工 QA 後才能形成正式判定。</li></ul><h2>結論</h2><p>本次正式計數線記錄 {crossing_count:,} 輛車，運行空間平均速度為 {_fmt(running_kmh, 1, " km/h")}，計算母體為 {effective_count:,} 條符合方向性道路進度規則的有效軌跡。{conclusion_conflict} 報告同時彙整 TTC、PET、PPET、TGAP、SGAP、DRAC、MDRAC 與 BR 八項指標；可用值數依序為 {metric_coverage_text}，未適用或無數值事件均保留原因，不以零替代。</p><h2>資料版本</h2>{_table(["項目", "版本", "狀態"], [["交通運行分析", f"第 {traffic_version or '—'} 版", "完成"], ["安全衝突分析", f"第 {conflict_version or '—'} 版", "完成"], ["報告日期", report_date, "技術草案"]])}'))
    pages.append(_page('<h2>參考資料</h2><p>Gettman, D., Pu, L., Sayed, T., and Shelby, S. Surrogate Safety Assessment Model and Validation Final Report. FHWA-HRT-08-051. Federal Highway Administration. June 2008.</p><p>AI SSAS 本次交通運行與安全衝突分析資料。</p>'))

    css = """
@page { size: Letter portrait; margin: .68in .72in .62in; }
body { margin:0; color:#000; font-family:"Noto Sans CJK TC","Microsoft JhengHei",sans-serif; font-size:10.5pt; line-height:1.25; }
.report-page { page-break-before:always; position:relative; }
.report-page.first { page-break-before:avoid; }
h1,h2,h3 { color:#000; page-break-after:avoid; font-weight:700; }
h1 { font-size:16pt; margin:14pt 0 7pt; } h2 { font-size:12.5pt; margin:10pt 0 5pt; } h3 { font-size:11pt; }
p { margin:0 0 6pt; } ul { margin:2pt 0 6pt 16pt; padding:0; } li { margin:0 0 3pt; }
.cover { text-align:center; padding-top:.12in; } .cover h1 { font-size:25pt; margin-bottom:10pt; }
.cover h2 { font-size:14pt; color:#17324d; margin:0 0 8pt; } .draft { color:#a33e42; font-weight:700; font-size:11pt; }
table { width:100%; border-collapse:collapse; table-layout:fixed; margin:4pt 0 7pt; page-break-inside:auto; font-size:9pt; }
thead { display:table-header-group; } tr { page-break-inside:avoid; }
th,td { border:1px solid #d9d9d9; padding:3pt 5pt; vertical-align:middle; overflow-wrap:anywhere; }
th { background:#17324d; color:#fff; text-align:center; font-weight:700; } tbody tr:nth-child(even) td { background:#f5f8fa; }
td:not(:first-child) { text-align:center; } table.compact { font-size:7.8pt; }
table.metric-applicability td:last-child { text-align:left; }
figure { margin:4pt auto 6pt; text-align:center; page-break-inside:avoid; } figure img { width:auto; height:auto; }
figcaption { margin-top:3pt; color:#5e6d76; font-size:9pt; }
.note { color:#5e6d76; font-size:8.5pt; line-height:1.15; }
.formula { text-align:center; color:#17324d; font-family:"Liberation Mono",monospace; font-weight:700; margin:14pt 0; }
"""
    document = f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><title>{_escape(title)}</title><style>{css}</style></head><body>{"".join(pages)}</body></html>'
    output.write_text(document, encoding="utf-8")

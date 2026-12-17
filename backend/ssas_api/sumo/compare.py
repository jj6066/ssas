"""Position and scalar-speed comparisons in the calibrated observation rectangle."""

from bisect import bisect_left
from itertools import pairwise
from collections import Counter
import math
from statistics import fmean

from .common import issue


def inside(p, geo):
    return 0 <= p["x_m"] <= geo["width"] and 0 <= p["y_m"] <= geo["height"]


def crossing(a, b, geo):
    # Clip a straight segment to the two rectangular slabs.
    lo, hi = 0.0, 1.0
    for key, bound in [("x_m", geo["width"]), ("y_m", geo["height"])]:
        delta = b[key] - a[key]
        if not delta:
            if not 0 <= a[key] <= bound:
                return None
            continue
        left, right = sorted((-a[key] / delta, (bound - a[key]) / delta))
        lo, hi = max(lo, left), min(hi, right)
    if hi <= lo:
        return None
    return tuple(a["time_s"] + f * (b["time_s"] - a["time_s"]) for f in (lo, hi))


def passage(points, geo):
    if not points:
        return None, "no_samples"
    if inside(points[0], geo) or inside(points[-1], geo):
        return None, "truncated"
    intervals = []
    for a, b in pairwise(points):
        if a["segment_id"] != b["segment_id"]:
            return None, "gap"
        interval = crossing(a, b, geo)
        if interval is None:
            continue
        if intervals and inside(a, geo):
            intervals[-1] = (intervals[-1][0], interval[1])
        else:
            intervals.append(interval)
    if len(intervals) != 1:
        return None, "multiple_passages" if intervals else "missing_boundary"
    start, end = intervals[0]
    return end - start, None


def sample_at(points, times, t):
    i = bisect_left(times, t)
    if i < len(times) and times[i] == t:
        return points[i]
    if not i or i == len(times):
        return None
    a, b = points[i - 1], points[i]
    if a["segment_id"] != b["segment_id"]:
        return None
    f = (t - times[i - 1]) / (times[i] - times[i - 1])
    return {
        k: None if a[k] is None or b[k] is None else a[k] + f * (b[k] - a[k])
        for k in ("x_m", "y_m", "speed_mps")
    }


def compare(vid, demand, trip, obs, sim, geo, teleported):
    times = [p["time_s"] for p in sim]
    distances, speeds = [], []
    positions = valid = 0
    reasons = []
    for a in obs:
        if not inside(a, geo):
            continue
        positions += 1
        valid += a["speed_mps"] is not None
        b = sample_at(sim, times, a["time_s"])
        if b is None or not inside(b, geo):
            continue
        distances.append((a["x_m"] - b["x_m"]) ** 2 + (a["y_m"] - b["y_m"]) ** 2)
        if a["speed_mps"] is not None and b["speed_mps"] is not None:
            speeds.append(abs(a["speed_mps"] - b["speed_mps"]))
    if not distances:
        reasons.append(issue("position_unpaired", "沒有共同有效位置樣本"))
    if not speeds:
        reasons.append(issue("speed_unpaired", "沒有共同有效速度樣本"))
    durations = []
    messages = {
        "no_samples": "缺少樣本",
        "gap": "軌跡中斷",
        "multiple_passages": "多次通過",
        "missing_boundary": "缺少進出證據",
        "truncated": "起點或終點已在觀測範圍內",
    }
    for label, pts in [("observed", obs), ("simulated", sim)]:
        value, reason = passage(pts, geo)
        durations.append(value)
        if reason:
            reasons.append(
                issue(
                    label + "_" + reason, ("實測" if label == "observed" else "模擬") + messages[reason]
                )
            )
    if teleported:
        reasons.append(issue("teleport", "模擬車輛曾瞬移"))
    ot, st = durations if not teleported and None not in durations else (None, None)
    actual = trip["actual_depart_s"]
    return dict(
        vehicle_id=vid,
        **{k: v for k, v in demand.items() if k not in ("lane", "position")},
        **trip,
        entry_delay_s=actual - demand["requested_depart_s"] if actual is not None else None,
        observed_first_s=obs[0]["time_s"],
        observed_last_s=obs[-1]["time_s"],
        simulated_first_s=times[0] if times else None,
        simulated_last_s=times[-1] if times else None,
        observed_travel_time_s=ot,
        simulated_travel_time_s=st,
        travel_time_delta_s=st - ot if st is not None else None,
        speed_mae_mps=fmean(speeds) if speeds else None,
        position_rmse_m=math.sqrt(fmean(distances)) if distances else None,
        position_paired_sample_count=len(distances),
        speed_paired_sample_count=len(speeds),
        position_coverage=len(distances) / positions if positions else None,
        speed_coverage=len(speeds) / valid if valid else None,
        comparison_reasons=reasons,
    )


def metric(rows, key, unit):
    values = sorted(r[key] for r in rows if r[key] is not None)

    def quantile(q):
        if not values:
            return None
        x = (len(values) - 1) * q
        i = math.floor(x)
        return values[i] + (x - i) * (values[math.ceil(x)] - values[i])

    return dict(
        unit=unit,
        n=len(values),
        excluded_count=len(rows) - len(values),
        mean=fmean(values) if values else None,
        p50=quantile(0.50),
        p95=quantile(0.95),
    )


def summarize(rows, teleports, collisions, removed):
    counts = Counter(r["arrival_status"] for r in rows)
    metrics = {
        k: metric(rows, k, u)
        for k, u in [
            ("entry_delay_s", "s"),
            ("speed_mae_mps", "m/s"),
            ("position_rmse_m", "m"),
            ("observed_travel_time_s", "s"),
            ("simulated_travel_time_s", "s"),
            ("travel_time_delta_s", "s"),
        ]
    }
    return dict(
        expected_vehicles=len(rows),
        departed_vehicles=len(rows) - counts["not_departed"],
        arrived_vehicles=counts["arrived"],
        not_departed_vehicles=counts["not_departed"],
        unfinished_vehicles=counts["running_at_end"],
        removed_vehicles=counts["removed"],
        removal_reasons=dict(removed),
        teleported_vehicles=len(teleports),
        collision_count=collisions,
        paired_vehicles=metrics["position_rmse_m"]["n"],
        comparable_speed_vehicles=metrics["speed_mae_mps"]["n"],
        comparable_travel_time_vehicles=metrics["travel_time_delta_s"]["n"],
    ), metrics

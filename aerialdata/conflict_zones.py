#!/usr/bin/env python3
"""Discover repeatable physical road conflict zones from qualified trajectories.

Only automatically qualified physical trajectories enter this stage.  The
declared 1.0 m observed-path rule remains unchanged.  Track-fit residuals are
used to report whether a result is boundary-sensitive; they never enlarge the
formal vehicle body or masquerade as absolute calibration accuracy.
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
from typing import Any, Iterable, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree


METHOD = "qualified-movement-corridor-conflict-zones-v2"
DEFAULT_SPATIAL_TOLERANCE_M = 1.0
DEFAULT_TEMPORAL_SEARCH_WINDOW_SECONDS = 5.0
DEFAULT_MINIMUM_APPROACH_SECONDS = 1.5
DEFAULT_MINIMUM_DEPARTURE_SECONDS = 0.3
# A road-section zone cannot be inferred from near-parallel trajectories.  A
# crossing candidate needs a substantial heading difference; merge/weave zones
# require a later corridor-overlap implementation and are deliberately not
# guessed from one vehicle pair.
TRANSVERSE_MINIMUM_ANGLE_DEGREES = 45.0
TRANSVERSE_MAXIMUM_ANGLE_DEGREES = 135.0
MINIMUM_INDEPENDENT_PAIR_SUPPORT = 2
PUBLISHABLE_RUN_STATUSES = {"processing", "qa_required", "approved", "failed"}


@dataclass(frozen=True)
class PathPoint:
    frame_number: int
    time_seconds: float
    x_m: float
    y_m: float


@dataclass(frozen=True)
class QualifiedPath:
    vehicle_id: int
    points: tuple[PathPoint, ...]
    line: LineString
    cumulative_distance_m: tuple[float, ...]
    precision_p95_m: float | None

    @property
    def start_time_seconds(self) -> float:
        return self.points[0].time_seconds

    @property
    def end_time_seconds(self) -> float:
        return self.points[-1].time_seconds


@dataclass(frozen=True)
class ConflictZoneObservation:
    vehicle_1_id: int
    vehicle_2_id: int
    x_m: float
    y_m: float
    path_separation_m: float
    vehicle_1_arrival_time_seconds: float
    vehicle_2_arrival_time_seconds: float
    arrival_time_gap_seconds: float
    segment_angle_degrees: float
    exact_path_intersection: bool
    geometry_kind: str
    precision_radius_m: float
    measurement_status: str
    evidence: dict[str, object]

    @property
    def pair_key(self) -> tuple[int, int]:
        return self.vehicle_1_id, self.vehicle_2_id


@dataclass(frozen=True)
class ConflictZone:
    zone_number: int
    geometry_kind: str
    x_m: float
    y_m: float
    precision_radius_m: float
    measurement_status: str
    observations: tuple[ConflictZoneObservation, ...]


def make_qualified_path(
    vehicle_id: int,
    points: Sequence[PathPoint],
    *,
    precision_p95_m: float | None,
) -> QualifiedPath:
    ordered = sorted(points, key=lambda point: (point.time_seconds, point.frame_number))
    if len(ordered) < 2:
        raise ValueError("qualified path requires at least two points")
    clean = [ordered[0]]
    for point in ordered[1:]:
        if point.time_seconds <= clean[-1].time_seconds:
            raise ValueError("qualified path time must increase")
        if math.hypot(point.x_m - clean[-1].x_m, point.y_m - clean[-1].y_m) > 1e-9:
            clean.append(point)
    if len(clean) < 2:
        raise ValueError("qualified path has no spatial extent")
    line = LineString([(point.x_m, point.y_m) for point in clean])
    cumulative = [0.0]
    for first, second in zip(clean, clean[1:]):
        cumulative.append(
            cumulative[-1] + math.hypot(second.x_m - first.x_m, second.y_m - first.y_m)
        )
    return QualifiedPath(
        vehicle_id=vehicle_id,
        points=tuple(clean),
        line=line,
        cumulative_distance_m=tuple(cumulative),
        precision_p95_m=precision_p95_m,
    )


def _time_at_distance(path: QualifiedPath, distance_m: float) -> float:
    cumulative = path.cumulative_distance_m
    if distance_m <= 0:
        return path.points[0].time_seconds
    if distance_m >= cumulative[-1]:
        return path.points[-1].time_seconds
    index = max(0, min(len(cumulative) - 2, bisect_right(cumulative, distance_m) - 1))
    span = cumulative[index + 1] - cumulative[index]
    fraction = 0.0 if span <= 1e-12 else (distance_m - cumulative[index]) / span
    return path.points[index].time_seconds + fraction * (
        path.points[index + 1].time_seconds - path.points[index].time_seconds
    )


def _heading_at_distance(path: QualifiedPath, distance_m: float) -> float:
    index = max(
        0,
        min(
            len(path.points) - 2,
            bisect_right(path.cumulative_distance_m, distance_m) - 1,
        ),
    )
    for offset in range(len(path.points) - 1):
        for candidate in (index - offset, index + offset):
            if 0 <= candidate < len(path.points) - 1:
                first, second = path.points[candidate : candidate + 2]
                dx, dy = second.x_m - first.x_m, second.y_m - first.y_m
                if math.hypot(dx, dy) > 1e-9:
                    return math.atan2(dy, dx)
    return 0.0


def _angle_difference_degrees(first: float, second: float) -> float:
    difference = abs(math.degrees(first - second)) % 360.0
    return min(difference, 360.0 - difference)


def _point_candidates(geometry: Any) -> list[Point]:
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Point":
        return [geometry]
    if geometry.geom_type == "LineString":
        return [geometry.interpolate(0.5, normalized=True)]
    result: list[Point] = []
    for part in getattr(geometry, "geoms", ()):
        result.extend(_point_candidates(part))
    return result


def _measurement_status(
    separation_m: float,
    first_precision_m: float | None,
    second_precision_m: float | None,
    tolerance_m: float,
) -> tuple[str, float]:
    known = [
        value
        for value in (first_precision_m, second_precision_m)
        if value is not None and math.isfinite(value) and value >= 0
    ]
    radius = max([separation_m / 2.0, *known])
    if len(known) != 2:
        return "precision_unvalidated", radius
    if separation_m + sum(known) > tolerance_m:
        return "boundary_sensitive", radius
    return "stable", radius


def _evaluate_candidate(
    first: QualifiedPath,
    second: QualifiedPath,
    first_point: Point,
    second_point: Point,
    *,
    exact: bool,
    spatial_tolerance_m: float,
    temporal_search_window_seconds: float,
    minimum_approach_seconds: float,
    minimum_departure_seconds: float,
) -> ConflictZoneObservation | None:
    separation = first_point.distance(second_point)
    if separation > spatial_tolerance_m:
        return None
    representative = Point(
        (first_point.x + second_point.x) / 2.0,
        (first_point.y + second_point.y) / 2.0,
    )
    first_distance = first.line.project(first_point)
    second_distance = second.line.project(second_point)
    first_arrival = _time_at_distance(first, first_distance)
    second_arrival = _time_at_distance(second, second_distance)
    arrival_gap = abs(first_arrival - second_arrival)
    if arrival_gap > temporal_search_window_seconds:
        return None
    approach = (
        first_arrival - first.start_time_seconds,
        second_arrival - second.start_time_seconds,
    )
    departure = (
        first.end_time_seconds - first_arrival,
        second.end_time_seconds - second_arrival,
    )
    if min(approach) < minimum_approach_seconds or min(departure) < minimum_departure_seconds:
        return None
    angle = _angle_difference_degrees(
        _heading_at_distance(first, first_distance),
        _heading_at_distance(second, second_distance),
    )
    if not (
        exact
        and TRANSVERSE_MINIMUM_ANGLE_DEGREES <= angle <= TRANSVERSE_MAXIMUM_ANGLE_DEGREES
    ):
        return None
    kind = "transverse_conflict_zone"
    status, precision_radius = _measurement_status(
        separation,
        first.precision_p95_m,
        second.precision_p95_m,
        spatial_tolerance_m,
    )
    first_id, second_id = sorted((first.vehicle_id, second.vehicle_id))
    if first.vehicle_id == first_id:
        ordered_arrivals = first_arrival, second_arrival
        ordered_precision = first.precision_p95_m, second.precision_p95_m
        ordered_approach = approach
        ordered_departure = departure
    else:
        ordered_arrivals = second_arrival, first_arrival
        ordered_precision = second.precision_p95_m, first.precision_p95_m
        ordered_approach = approach[1], approach[0]
        ordered_departure = departure[1], departure[0]
    return ConflictZoneObservation(
        vehicle_1_id=first_id,
        vehicle_2_id=second_id,
        x_m=representative.x,
        y_m=representative.y,
        path_separation_m=separation,
        vehicle_1_arrival_time_seconds=ordered_arrivals[0],
        vehicle_2_arrival_time_seconds=ordered_arrivals[1],
        arrival_time_gap_seconds=arrival_gap,
        segment_angle_degrees=angle,
        exact_path_intersection=exact,
        geometry_kind=kind,
        precision_radius_m=precision_radius,
        measurement_status=status,
        evidence={
            "vehicle_precision_p95_m": [*ordered_precision],
            "precision_semantics": "track_fit_proxy_not_absolute_accuracy",
            "approach_observation_seconds": [*ordered_approach],
            "departure_observation_seconds": [*ordered_departure],
        },
    )


def discover_conflict_observations(
    paths: Sequence[QualifiedPath],
    *,
    spatial_tolerance_m: float = DEFAULT_SPATIAL_TOLERANCE_M,
    temporal_search_window_seconds: float = DEFAULT_TEMPORAL_SEARCH_WINDOW_SECONDS,
    minimum_approach_seconds: float = DEFAULT_MINIMUM_APPROACH_SECONDS,
    minimum_departure_seconds: float = DEFAULT_MINIMUM_DEPARTURE_SECONDS,
) -> tuple[list[ConflictZoneObservation], dict[str, int]]:
    if min(
        spatial_tolerance_m,
        temporal_search_window_seconds,
        minimum_approach_seconds,
        minimum_departure_seconds,
    ) <= 0:
        raise ValueError("conflict-zone limits must be positive")
    geometries = [path.line for path in paths]
    tree = STRtree(geometries)
    counters: Counter[str] = Counter()
    observations: list[ConflictZoneObservation] = []
    for first_index, first in enumerate(paths):
        for second_index_value in tree.query(first.line.buffer(spatial_tolerance_m)):
            second_index = int(second_index_value)
            if second_index <= first_index:
                continue
            counters["spatial_index_pairs"] += 1
            second = paths[second_index]
            disjoint_time_gap = max(first.start_time_seconds, second.start_time_seconds) - min(
                first.end_time_seconds, second.end_time_seconds
            )
            if disjoint_time_gap > temporal_search_window_seconds:
                counters["outside_temporal_search_window"] += 1
                continue
            distance = first.line.distance(second.line)
            if distance > spatial_tolerance_m:
                counters["outside_spatial_tolerance"] += 1
                continue
            intersection = first.line.intersection(second.line)
            candidates: list[ConflictZoneObservation] = []
            if not intersection.is_empty:
                for point in _point_candidates(intersection):
                    candidate = _evaluate_candidate(
                        first,
                        second,
                        point,
                        point,
                        exact=True,
                        spatial_tolerance_m=spatial_tolerance_m,
                        temporal_search_window_seconds=temporal_search_window_seconds,
                        minimum_approach_seconds=minimum_approach_seconds,
                        minimum_departure_seconds=minimum_departure_seconds,
                    )
                    if candidate is not None:
                        candidates.append(candidate)
            if not candidates:
                counters["insufficient_timing_or_observation_window"] += 1
                continue
            selected = min(
                candidates,
                key=lambda row: (
                    row.arrival_time_gap_seconds,
                    row.path_separation_m,
                    row.x_m,
                    row.y_m,
                ),
            )
            observations.append(selected)
            counters[selected.geometry_kind] += 1
            counters[selected.measurement_status] += 1
    observations.sort(
        key=lambda row: (row.vehicle_1_id, row.vehicle_2_id, row.x_m, row.y_m)
    )
    counters["qualified_paths"] = len(paths)
    counters["accepted_pair_observations"] = len(observations)
    return observations, dict(sorted(counters.items()))


def cluster_conflict_zones(
    observations: Sequence[ConflictZoneObservation],
    *,
    cluster_radius_m: float = DEFAULT_SPATIAL_TOLERANCE_M,
) -> list[ConflictZone]:
    if cluster_radius_m <= 0:
        raise ValueError("cluster_radius_m must be positive")
    groups: list[list[ConflictZoneObservation]] = []
    for observation in sorted(
        observations,
        key=lambda row: (row.geometry_kind, row.x_m, row.y_m, row.pair_key),
    ):
        eligible_groups = [
            group
            for group in groups
            if group[0].geometry_kind == observation.geometry_kind
            and all(
                math.hypot(member.x_m - observation.x_m, member.y_m - observation.y_m)
                <= cluster_radius_m
                for member in group
            )
        ]
        if eligible_groups:
            group = min(
                eligible_groups,
                key=lambda members: math.hypot(
                    statistics.fmean(row.x_m for row in members) - observation.x_m,
                    statistics.fmean(row.y_m for row in members) - observation.y_m,
                ),
            )
            group.append(observation)
        else:
            groups.append([observation])
    zones: list[ConflictZone] = []
    def has_independent_pair_support(group: Sequence[ConflictZoneObservation]) -> bool:
        """Require repeated evidence without reusing a single vehicle trajectory.

        Two observations such as (A, B) and (B, C) are not two independent
        movement-corridor observations: B alone can create both intersections.
        A greedy maximal matching is sufficient here because the required
        support is two disjoint vehicle pairs.
        """
        used: set[int] = set()
        matched = 0
        for row in sorted(group, key=lambda value: value.pair_key):
            if row.vehicle_1_id in used or row.vehicle_2_id in used:
                continue
            used.update(row.pair_key)
            matched += 1
            if matched >= MINIMUM_INDEPENDENT_PAIR_SUPPORT:
                return True
        return False

    supported_groups = [group for group in groups if has_independent_pair_support(group)]
    for number, group in enumerate(
        sorted(
            supported_groups,
            key=lambda members: (
                members[0].geometry_kind,
                statistics.fmean(row.x_m for row in members),
                statistics.fmean(row.y_m for row in members),
            ),
        ),
        start=1,
    ):
        statuses = {row.measurement_status for row in group}
        status = (
            "precision_unvalidated"
            if "precision_unvalidated" in statuses
            else "boundary_sensitive"
            if "boundary_sensitive" in statuses
            else "stable"
        )
        x_m = statistics.fmean(row.x_m for row in group)
        y_m = statistics.fmean(row.y_m for row in group)
        radius = max(
            row.precision_radius_m
            + math.hypot(row.x_m - x_m, row.y_m - y_m)
            for row in group
        )
        zones.append(
            ConflictZone(
                zone_number=number,
                geometry_kind=group[0].geometry_kind,
                x_m=x_m,
                y_m=y_m,
                precision_radius_m=radius,
                measurement_status=status,
                observations=tuple(group),
            )
        )
    return zones


def _load_source(connection: Any, run_id: UUID) -> tuple[dict[str, Any], list[QualifiedPath]]:
    source = connection.execute(
        """
        SELECT kinematics.id AS physical_kinematics_run_id,
               track.id AS physical_track_run_id,track.time_basis_id,
               kinematics.source_checksum_sha256,
               basis.seconds_per_frame
        FROM tracking.physical_track_run AS track
        JOIN tracking.physical_kinematics_run AS kinematics
          ON kinematics.physical_track_run_id=track.id
        JOIN core.video_time_basis AS basis ON basis.id=track.time_basis_id
        WHERE track.run_id=%s AND track.status='succeeded'
          AND kinematics.status='succeeded'
        ORDER BY track.version DESC,kinematics.version DESC LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not source:
        raise ValueError("Run 缺少成功的 physical trajectory lineage")
    rows = connection.execute(
        """
        SELECT sample.flag AS vehicle_id,sample.frameid AS frame_number,sample.physical_time_seconds,
               sample.center_x_m,sample.center_y_m,
               (qualification.evidence->'detected_smoothing_residual_m'->>'p95')
                   ::double precision AS precision_p95_m
        FROM tracking.carlist AS sample
        JOIN tracking.physical_kinematics_run AS kinematics
          ON kinematics.id=%s
        JOIN tracking.physical_track_run AS physical_track
          ON physical_track.id=kinematics.physical_track_run_id
         AND physical_track.run_id=sample.run_id
        JOIN tracking.safety_track_qualification AS qualification
          ON qualification.physical_kinematics_run_id=kinematics.id
         AND qualification.vehicle_id=sample.flag
        WHERE sample.flag>=0
          AND qualification.safety_eligible
        ORDER BY sample.flag,sample.physical_time_seconds,sample.frameid
        """,
        (source["physical_kinematics_run_id"],),
    ).fetchall()
    by_vehicle: dict[int, list[PathPoint]] = defaultdict(list)
    precision: dict[int, float | None] = {}
    for row in rows:
        vehicle_id = int(row["vehicle_id"])
        by_vehicle[vehicle_id].append(
            PathPoint(
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["physical_time_seconds"]),
                x_m=float(row["center_x_m"]),
                y_m=float(row["center_y_m"]),
            )
        )
        precision[vehicle_id] = (
            float(row["precision_p95_m"])
            if row["precision_p95_m"] is not None
            else None
        )
    paths = [
        make_qualified_path(vehicle_id, points, precision_p95_m=precision[vehicle_id])
        for vehicle_id, points in sorted(by_vehicle.items())
    ]
    if not paths:
        raise ValueError("沒有安全分析有效軌跡")
    return dict(source), paths


def _summary(
    source: dict[str, Any],
    zones: Sequence[ConflictZone],
    observations: Sequence[ConflictZoneObservation],
    counters: dict[str, int],
    parameters: dict[str, object],
) -> dict[str, object]:
    return {
        "status": "computed_not_published",
        "method": METHOD,
        "physical_track_run_id": str(source["physical_track_run_id"]),
        "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
        "time_basis_id": str(source["time_basis_id"]),
        "qualified_path_count": int(counters.get("qualified_paths", 0)),
        "conflict_zone_count": len(zones),
        "pair_observation_count": len(observations),
        "zone_kind_counts": dict(sorted(Counter(zone.geometry_kind for zone in zones).items())),
        "zone_measurement_status_counts": dict(sorted(Counter(zone.measurement_status for zone in zones).items())),
        "pair_measurement_status_counts": dict(sorted(Counter(row.measurement_status for row in observations).items())),
        "counters": counters,
        "parameters": parameters,
    }


def _json_observation(row: ConflictZoneObservation) -> dict[str, object]:
    return asdict(row)


def publish_conflict_zones(
    connection: Any,
    run_id: UUID,
    output_dir: Path,
    *,
    spatial_tolerance_m: float = DEFAULT_SPATIAL_TOLERANCE_M,
    temporal_search_window_seconds: float = DEFAULT_TEMPORAL_SEARCH_WINDOW_SECONDS,
    minimum_approach_seconds: float = DEFAULT_MINIMUM_APPROACH_SECONDS,
    minimum_departure_seconds: float = DEFAULT_MINIMUM_DEPARTURE_SECONDS,
    dry_run: bool = False,
) -> dict[str, object]:
    source, paths = _load_source(connection, run_id)
    observations, counters = discover_conflict_observations(
        paths,
        spatial_tolerance_m=spatial_tolerance_m,
        temporal_search_window_seconds=temporal_search_window_seconds,
        minimum_approach_seconds=minimum_approach_seconds,
        minimum_departure_seconds=minimum_departure_seconds,
    )
    zones = cluster_conflict_zones(observations, cluster_radius_m=spatial_tolerance_m)
    parameters = {
        "spatial_tolerance_m": spatial_tolerance_m,
        "spatial_tolerance_semantics": "declared_observed_path_rule_not_vehicle_body_inflation",
        "temporal_search_window_seconds": temporal_search_window_seconds,
        "temporal_search_semantics": "candidate_recall_not_risk_threshold",
        "minimum_approach_seconds": minimum_approach_seconds,
        "minimum_departure_seconds": minimum_departure_seconds,
        "trajectory_gate": "tracking.safety_track_qualification.safety_eligible",
        "manual_review_dependency": False,
        "precision_model": "per_track_detected_smoothing_residual_p95_proxy",
        "precision_claim": "not_absolute_accuracy_or_confidence_interval",
        "calibration_accuracy_status": "independent_validation_not_available",
        "zone_cluster_complete_link_radius_m": spatial_tolerance_m,
    }
    summary = _summary(source, zones, observations, counters, parameters)
    signature = hashlib.sha256(
        (
            str(source["source_checksum_sha256"])
            + METHOD
            + json.dumps(
                {
                    "parameters": parameters,
                    "observations": [_json_observation(row) for row in observations],
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        ).encode("utf-8")
    ).hexdigest()

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "observations.json").write_text(
        json.dumps([_json_observation(row) for row in observations], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with connection.transaction(force_rollback=dry_run), connection.cursor() as cursor:
        run = cursor.execute(
            "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE", (run_id,)
        ).fetchone()
        if not run or run["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing run is not publishable")
        cursor.execute("DELETE FROM analysis.conflict_zone_run WHERE run_id=%s", (run_id,))
        inserted = cursor.execute(
            """
            INSERT INTO analysis.conflict_zone_run (
                run_id,physical_track_run_id,physical_kinematics_run_id,
                version,status,method,source_signature,parameters
            ) VALUES (%s,%s,%s,1,'running',%s,%s,%s)
            RETURNING id
            """,
            (
                run_id,
                source["physical_track_run_id"],
                source["physical_kinematics_run_id"],
                METHOD,
                signature,
                Jsonb(parameters),
            ),
        ).fetchone()
        zone_run_id = inserted["id"]
        zone_rows: list[dict[str, object]] = []
        allowlist: list[dict[str, object]] = []
        for zone in zones:
            evidence = {
                "arrival_time_gap_seconds": {
                    "minimum": min(row.arrival_time_gap_seconds for row in zone.observations),
                    "median": statistics.median(row.arrival_time_gap_seconds for row in zone.observations),
                    "maximum": max(row.arrival_time_gap_seconds for row in zone.observations),
                },
                "path_separation_m": {
                    "minimum": min(row.path_separation_m for row in zone.observations),
                    "maximum": max(row.path_separation_m for row in zone.observations),
                },
                "support_semantics": "qualified_vehicle_pairs_in_this_processing_run",
            }
            zone_id = cursor.execute(
                """
                INSERT INTO analysis.conflict_zone (
                    conflict_zone_run_id,zone_number,geometry_kind,
                    representative_position,precision_radius_m,
                    support_pair_count,measurement_status,evidence
                ) VALUES (%s,%s,%s,ST_MakePoint(%s,%s),%s,%s,%s,%s)
                RETURNING id
                """,
                (
                    zone_run_id,
                    zone.zone_number,
                    zone.geometry_kind,
                    zone.x_m,
                    zone.y_m,
                    zone.precision_radius_m,
                    len(zone.observations),
                    zone.measurement_status,
                    Jsonb(evidence),
                ),
            ).fetchone()["id"]
            zone_rows.append(
                {
                    "id": str(zone_id),
                    "zone_number": zone.zone_number,
                    "geometry_kind": zone.geometry_kind,
                    "x_m": zone.x_m,
                    "y_m": zone.y_m,
                    "precision_radius_m": zone.precision_radius_m,
                    "support_pair_count": len(zone.observations),
                    "measurement_status": zone.measurement_status,
                    "evidence": evidence,
                }
            )
            for observation in zone.observations:
                cursor.execute(
                    """
                    INSERT INTO analysis.conflict_zone_observation (
                        conflict_zone_id,run_id,vehicle_1_id,vehicle_2_id,
                        representative_position,path_separation_m,
                        vehicle_1_arrival_time_seconds,vehicle_2_arrival_time_seconds,
                        arrival_time_gap_seconds,segment_angle_degrees,
                        exact_path_intersection,measurement_status,evidence
                    ) VALUES (
                        %s,%s,%s,%s,ST_MakePoint(%s,%s),%s,%s,%s,%s,%s,%s,%s,%s
                    )
                    """,
                    (
                        zone_id,
                        run_id,
                        observation.vehicle_1_id,
                        observation.vehicle_2_id,
                        observation.x_m,
                        observation.y_m,
                        observation.path_separation_m,
                        observation.vehicle_1_arrival_time_seconds,
                        observation.vehicle_2_arrival_time_seconds,
                        observation.arrival_time_gap_seconds,
                        observation.segment_angle_degrees,
                        observation.exact_path_intersection,
                        observation.measurement_status,
                        Jsonb(observation.evidence),
                    ),
                )
                allowlist.append(
                    {
                        "conflict_zone_id": str(zone_id),
                        "zone_number": zone.zone_number,
                        "geometry_kind": zone.geometry_kind,
                        **_json_observation(observation),
                    }
                )
        published_summary = summary | {
            "status": "succeeded",
            "conflict_zone_run_id": str(zone_run_id),
            "source_signature": signature,
            "version": 1,
        }
        cursor.execute(
            """
            UPDATE analysis.conflict_zone_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s
            """,
            (Jsonb(published_summary), zone_run_id),
        )
    (output_dir / "zones.json").write_text(
        json.dumps(zone_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "allowed-pairs.json").write_text(
        json.dumps(allowlist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "summary.json").write_text(
        json.dumps(published_summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return published_summary


def _connect() -> Any:
    dsn = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if not dsn:
        raise ValueError("SSAS_DATABASE_DSN is required")
    return psycopg.connect(dsn, row_factory=dict_row)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--spatial-tolerance", type=float, default=DEFAULT_SPATIAL_TOLERANCE_M)
    parser.add_argument("--temporal-search-window", type=float, default=DEFAULT_TEMPORAL_SEARCH_WINDOW_SECONDS)
    parser.add_argument("--minimum-approach", type=float, default=DEFAULT_MINIMUM_APPROACH_SECONDS)
    parser.add_argument("--minimum-departure", type=float, default=DEFAULT_MINIMUM_DEPARTURE_SECONDS)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        with _connect() as connection:
            result = publish_conflict_zones(
                connection,
                arguments.run_id,
                arguments.output_dir,
                spatial_tolerance_m=arguments.spatial_tolerance,
                temporal_search_window_seconds=arguments.temporal_search_window,
                minimum_approach_seconds=arguments.minimum_approach,
                minimum_departure_seconds=arguments.minimum_departure,
                dry_run=arguments.dry_run,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, psycopg.Error) as exc:
        print(f"conflict-zone calculation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

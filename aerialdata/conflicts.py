#!/usr/bin/env python3
"""Build versioned road-section conflict events from PostgreSQL safety samples.

The event lifecycle follows the FHWA SSAM report: a vehicle pair enters an
event while TTC is at or below the configured threshold, contiguous samples
belong to one event, and the event ends when the pair is no longer below that
threshold.  The existing SUMO/TraCI road-following samples remain immutable;
this module aggregates them into auditable event records and metric series.

This analyzer is intentionally limited to road sections.  PET/PPET and crossing
conflicts require a separate intersection/roundabout conflict-space pipeline.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import getpass
import hashlib
import json
import math
import statistics
import sys
from typing import Any, Iterable, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ANALYSIS_METHOD = "fhwa-ssam-road-section-event-v1"
METRIC_VERSION = "sumo-traci-road-section-conflict-v1"

METRIC_SPECS: dict[str, dict[str, Any]] = {
    "TTC": {
        "attribute": "ttc_seconds",
        "aggregation": "min",
        "formula": "space_gap / closing_speed when closing_speed > 0",
    },
    "DRAC": {
        "attribute": "drac_mps2",
        "aggregation": "max",
        "formula": "0.5 * closing_speed^2 / space_gap",
    },
    "MDRAC": {
        "attribute": "mdrac_mps2",
        "aggregation": "max",
        "formula": "0.5 * closing_speed / (TTC - perception_reaction_time)",
    },
    "BR": {
        "attribute": "brake_rate_mps2",
        "aggregation": "max",
        "formula": "max(0, -ego_longitudinal_acceleration)",
    },
    "SGAP": {
        "attribute": "space_gap_m",
        "aggregation": "min",
        "formula": "SUMO leader gap from ego front plus minGap to leader rear",
    },
    "TGAP": {
        "attribute": "time_gap_seconds",
        "aggregation": "min",
        "formula": "SGAP / ego_speed when ego_speed > 0",
    },
}

EXPECTED_UNAVAILABLE_FLAGS = {"mdrac_undefined_at_or_below_prt"}


@dataclass(frozen=True)
class ConflictParameters:
    maximum_ttc_seconds: float = 1.5
    critical_ttc_seconds: float = 0.5
    high_ttc_seconds: float = 1.0
    maximum_frame_gap: int = 1
    maximum_time_gap_seconds: float = 0.5
    minimum_duration_seconds: float = 0.5
    near_zero_gap_m: float = 0.5
    extreme_drac_mps2: float = 15.0
    ttc_resolution_seconds: float = 0.1
    perception_reaction_time_seconds: float = 1.0

    def validate(self) -> None:
        if self.maximum_ttc_seconds <= 0:
            raise ValueError("maximum_ttc_seconds 必須大於 0")
        if not 0 < self.critical_ttc_seconds <= self.high_ttc_seconds <= self.maximum_ttc_seconds:
            raise ValueError("TTC 嚴重度門檻順序無效")
        if self.maximum_frame_gap < 1:
            raise ValueError("maximum_frame_gap 必須至少為 1")
        if self.maximum_time_gap_seconds <= 0:
            raise ValueError("maximum_time_gap_seconds 必須大於 0")
        if self.minimum_duration_seconds < 0:
            raise ValueError("minimum_duration_seconds 不可小於 0")
        if self.near_zero_gap_m < 0 or self.extreme_drac_mps2 <= 0:
            raise ValueError("品質門檻無效")
        if self.ttc_resolution_seconds <= 0 or self.perception_reaction_time_seconds <= 0:
            raise ValueError("時間參數必須大於 0")

    def as_dict(self) -> dict[str, float | int]:
        return {
            "maximum_ttc_seconds": self.maximum_ttc_seconds,
            "critical_ttc_seconds": self.critical_ttc_seconds,
            "high_ttc_seconds": self.high_ttc_seconds,
            "maximum_frame_gap": self.maximum_frame_gap,
            "maximum_time_gap_seconds": self.maximum_time_gap_seconds,
            "minimum_duration_seconds": self.minimum_duration_seconds,
            "near_zero_gap_m": self.near_zero_gap_m,
            "extreme_drac_mps2": self.extreme_drac_mps2,
            "ttc_resolution_seconds": self.ttc_resolution_seconds,
            "perception_reaction_time_seconds": self.perception_reaction_time_seconds,
        }


@dataclass(frozen=True)
class ConflictSample:
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    lane_id: str
    x_m: float | None
    y_m: float | None
    ego_speed_mps: float | None
    leader_speed_mps: float | None
    relative_speed_mps: float | None
    space_gap_m: float | None
    time_gap_seconds: float | None
    ttc_seconds: float | None
    drac_mps2: float | None
    mdrac_mps2: float | None
    brake_rate_mps2: float | None
    source_kind: str | None = None
    quality_flags: tuple[str, ...] = ()

    @property
    def pair_key(self) -> tuple[int, int]:
        return tuple(sorted((self.vehicle_id, self.leader_vehicle_id)))


@dataclass(frozen=True)
class MetricExtreme:
    aggregation: str
    value: float | None
    time_seconds: float | None
    quality_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConflictEvent:
    ego_vehicle_id: int
    foe_vehicle_id: int
    begin_frame: int
    critical_frame: int
    end_frame: int
    begin_time_seconds: float
    critical_time_seconds: float
    end_time_seconds: float
    encounter_type: str
    severity: str
    x_m: float | None
    y_m: float | None
    samples: tuple[ConflictSample, ...]
    metrics: dict[str, MetricExtreme]
    quality_flags: tuple[str, ...]
    qa_status: str

    @property
    def duration_seconds(self) -> float:
        return self.end_time_seconds - self.begin_time_seconds


@dataclass(frozen=True)
class AnalysisContext:
    run_id: UUID
    project_id: UUID
    site_id: UUID
    calibration_id: UUID
    sumo_run_id: UUID
    kinematics_run_id: UUID
    sumo_version: str
    source_signature: str
    site_context: str
    fps: float


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(float(value))


def _metric_extreme(samples: Sequence[ConflictSample], code: str) -> MetricExtreme:
    spec = METRIC_SPECS[code]
    attribute = str(spec["attribute"])
    aggregation = str(spec["aggregation"])
    available = [
        (float(value), sample.time_seconds)
        for sample in samples
        if _finite(value := getattr(sample, attribute))
    ]
    if not available:
        return MetricExtreme(aggregation, None, None, ("unavailable",))
    selected = min(available) if aggregation == "min" else max(available)
    return MetricExtreme(aggregation, selected[0], selected[1])


def severity_for_ttc(ttc_seconds: float, parameters: ConflictParameters) -> str:
    if ttc_seconds <= parameters.critical_ttc_seconds:
        return "critical"
    if ttc_seconds <= parameters.high_ttc_seconds:
        return "high"
    return "moderate"


def _finish_event(
    samples: Sequence[ConflictSample],
    *,
    parameters: ConflictParameters,
    unreliable_vehicle_ids: frozenset[int],
) -> ConflictEvent:
    ordered = tuple(sorted(samples, key=lambda row: (row.frame_number, row.time_seconds)))
    critical = min(
        (row for row in ordered if _finite(row.ttc_seconds)),
        key=lambda row: (float(row.ttc_seconds), row.time_seconds),
    )
    lanes = {row.lane_id for row in ordered}
    directed_roles = {(row.vehicle_id, row.leader_vehicle_id) for row in ordered}
    encounter_type = "lane_change" if len(lanes) > 1 or len(directed_roles) > 1 else "rear_end"

    flags = {flag for row in ordered for flag in row.quality_flags}
    if len(ordered) == 1:
        flags.add("single_sample_event")
    duration = ordered[-1].time_seconds - ordered[0].time_seconds
    if duration + 1e-9 < parameters.minimum_duration_seconds:
        flags.add("short_duration")
    if unreliable_vehicle_ids.intersection(critical.pair_key):
        flags.add("known_identity_fragmentation")
    if any(
        _finite(row.space_gap_m) and float(row.space_gap_m) <= parameters.near_zero_gap_m
        for row in ordered
    ):
        flags.add("near_zero_space_gap")
    if any(
        _finite(row.drac_mps2) and float(row.drac_mps2) >= parameters.extreme_drac_mps2
        for row in ordered
    ):
        flags.add("extreme_drac")
    if float(critical.ttc_seconds) < parameters.ttc_resolution_seconds:
        flags.add("ttc_below_method_resolution")
    if len(directed_roles) > 1:
        flags.add("role_reversal")
    if critical.source_kind == "interpolated":
        flags.add("interpolated_critical_sample")
    if critical.x_m is None or critical.y_m is None:
        flags.add("missing_critical_position")

    review_flags = flags - EXPECTED_UNAVAILABLE_FLAGS
    metrics = {code: _metric_extreme(ordered, code) for code in METRIC_SPECS}
    return ConflictEvent(
        ego_vehicle_id=critical.vehicle_id,
        foe_vehicle_id=critical.leader_vehicle_id,
        begin_frame=ordered[0].frame_number,
        critical_frame=critical.frame_number,
        end_frame=ordered[-1].frame_number,
        begin_time_seconds=ordered[0].time_seconds,
        critical_time_seconds=critical.time_seconds,
        end_time_seconds=ordered[-1].time_seconds,
        encounter_type=encounter_type,
        severity=severity_for_ttc(float(critical.ttc_seconds), parameters),
        x_m=critical.x_m,
        y_m=critical.y_m,
        samples=ordered,
        metrics=metrics,
        quality_flags=tuple(sorted(flags)),
        qa_status="needs_review" if review_flags else "pending",
    )


def group_conflict_events(
    samples: Iterable[ConflictSample],
    *,
    parameters: ConflictParameters = ConflictParameters(),
    unreliable_vehicle_ids: Iterable[int] = (),
) -> list[ConflictEvent]:
    """Aggregate contiguous below-threshold samples for each unordered pair."""
    parameters.validate()
    candidates = [
        sample
        for sample in samples
        if sample.vehicle_id != sample.leader_vehicle_id
        and _finite(sample.ttc_seconds)
        and 0 <= float(sample.ttc_seconds) <= parameters.maximum_ttc_seconds
    ]
    by_pair: dict[tuple[int, int], list[ConflictSample]] = defaultdict(list)
    for sample in candidates:
        by_pair[sample.pair_key].append(sample)

    unreliable = frozenset(int(value) for value in unreliable_vehicle_ids)
    events: list[ConflictEvent] = []
    for pair_samples in by_pair.values():
        ordered = sorted(pair_samples, key=lambda row: (row.frame_number, row.time_seconds))
        current: list[ConflictSample] = []
        for sample in ordered:
            if current:
                prior = current[-1]
                frame_gap = sample.frame_number - prior.frame_number
                time_gap = sample.time_seconds - prior.time_seconds
                if (
                    frame_gap < 1
                    or frame_gap > parameters.maximum_frame_gap
                    or time_gap <= 0
                    or time_gap > parameters.maximum_time_gap_seconds
                ):
                    events.append(
                        _finish_event(
                            current,
                            parameters=parameters,
                            unreliable_vehicle_ids=unreliable,
                        )
                    )
                    current = []
            current.append(sample)
        if current:
            events.append(
                _finish_event(
                    current,
                    parameters=parameters,
                    unreliable_vehicle_ids=unreliable,
                )
            )
    return sorted(events, key=lambda row: (row.critical_time_seconds, row.ego_vehicle_id, row.foe_vehicle_id))


def percentile(values: Sequence[float], fraction: float) -> float | None:
    clean = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    position = (len(clean) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return clean[lower]
    weight = position - lower
    return clean[lower] * (1 - weight) + clean[upper] * weight


def describe(values: Iterable[float]) -> dict[str, float | int | None]:
    clean = [float(value) for value in values if math.isfinite(float(value))]
    if not clean:
        return {"count": 0, "min": None, "median": None, "mean": None, "p85": None, "max": None}
    return {
        "count": len(clean),
        "min": min(clean),
        "median": statistics.median(clean),
        "mean": statistics.fmean(clean),
        "p85": percentile(clean, 0.85),
        "max": max(clean),
    }


def summarize(events: Sequence[ConflictEvent]) -> dict[str, Any]:
    severity = Counter(event.severity for event in events)
    encounters = Counter(event.encounter_type for event in events)
    qa = Counter(event.qa_status for event in events)
    flags = Counter(flag for event in events for flag in event.quality_flags)
    metric_distributions = {
        code: describe(
            event.metrics[code].value
            for event in events
            if event.metrics[code].value is not None
        )
        for code in METRIC_SPECS
    }
    return {
        "event_count": len(events),
        "severity_counts": dict(sorted(severity.items())),
        "encounter_counts": dict(sorted(encounters.items())),
        "qa_status_counts": dict(sorted(qa.items())),
        "quality_flag_counts": dict(sorted(flags.items())),
        "metric_distributions": metric_distributions,
        "scope": {
            "included": list(METRIC_SPECS),
            "excluded": ["PET", "PPET", "crossing", "roundabout", "intersection"],
        },
    }


def connect(dsn: str, password: str | None):
    arguments = {"password": password} if password is not None else {}
    return psycopg.connect(dsn, **arguments)


def load_context(connection: Any, run_id: UUID) -> AnalysisContext:
    row = connection.execute(
        """
        SELECT run.id,run.project_id,project.site_id,run.calibration_id,
               site.road_type,video.fps,run.status,
               sumo.id,sumo.kinematics_run_id,sumo.sumo_version,
               sumo.source_signature
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.site AS site ON site.id=project.site_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        JOIN LATERAL (
            SELECT candidate.*
            FROM analysis.sumo_run AS candidate
            WHERE candidate.run_id=run.id AND candidate.status='succeeded'
            ORDER BY candidate.version DESC
            LIMIT 1
        ) AS sumo ON true
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"找不到 run 或成功的 SUMO 分析: {run_id}")
    (
        found_run_id,
        project_id,
        site_id,
        calibration_id,
        site_context,
        fps,
        run_status,
        sumo_run_id,
        kinematics_run_id,
        sumo_version,
        source_signature,
    ) = row
    if run_status not in {"qa_required", "approved"}:
        raise ValueError(f"processing_run 尚未完成 SUMO 階段: {run_status}")
    if site_context != "road_section":
        raise ValueError(f"目前只支援 road_section，實際為 {site_context!r}")
    if kinematics_run_id is None:
        raise ValueError("SUMO run 未綁定 kinematics_run")
    if fps is None or float(fps) <= 0:
        raise ValueError("影片 FPS 無效")
    return AnalysisContext(
        run_id=found_run_id,
        project_id=project_id,
        site_id=site_id,
        calibration_id=calibration_id,
        sumo_run_id=sumo_run_id,
        kinematics_run_id=kinematics_run_id,
        sumo_version=str(sumo_version),
        source_signature=str(source_signature),
        site_context=str(site_context),
        fps=float(fps),
    )


def _json_flags(*values: Any) -> tuple[str, ...]:
    result: set[str] = set()
    for value in values:
        if isinstance(value, (list, tuple)):
            result.update(str(item) for item in value)
    return tuple(sorted(result))


def load_candidate_samples(
    connection: Any,
    context: AnalysisContext,
    maximum_ttc_seconds: float,
) -> tuple[list[ConflictSample], dict[str, int]]:
    counts = connection.execute(
        """
        SELECT count(*) AS total_samples,
               count(*) FILTER (WHERE leader_vehicle_id IS NOT NULL) AS leader_samples,
               count(*) FILTER (WHERE ttc_seconds IS NOT NULL) AS ttc_samples,
               count(*) FILTER (WHERE ttc_seconds BETWEEN 0 AND %s) AS candidate_samples
        FROM analysis.road_section_safety_sample
        WHERE sumo_run_id=%s
        """,
        (maximum_ttc_seconds, context.sumo_run_id),
    ).fetchone()
    rows = connection.execute(
        """
        SELECT safety.vehicle_id,safety.leader_vehicle_id,safety.frame_number,
               safety.time_seconds,safety.lane_id,kin.x_smooth_m,kin.y_smooth_m,
               kin.speed_mps,safety.leader_speed_mps,safety.relative_speed_mps,
               safety.space_gap_m,safety.time_gap_seconds,safety.ttc_seconds,
               safety.drac_mps2,safety.mdrac_mps2,safety.brake_rate_mps2,
               kin.source_kind,safety.quality_flags,kin.quality_flags
        FROM analysis.road_section_safety_sample AS safety
        JOIN analysis.kinematics_sample AS kin
          ON kin.kinematics_run_id=%s
         AND kin.run_id=safety.run_id
         AND kin.vehicle_id=safety.vehicle_id
         AND kin.frame_number=safety.frame_number
        WHERE safety.sumo_run_id=%s
          AND safety.leader_vehicle_id IS NOT NULL
          AND safety.ttc_seconds BETWEEN 0 AND %s
        ORDER BY safety.frame_number,safety.vehicle_id,safety.leader_vehicle_id
        """,
        (context.kinematics_run_id, context.sumo_run_id, maximum_ttc_seconds),
    ).fetchall()
    samples = [
        ConflictSample(
            vehicle_id=int(row[0]),
            leader_vehicle_id=int(row[1]),
            frame_number=int(row[2]),
            time_seconds=float(row[3]),
            lane_id=str(row[4]),
            x_m=float(row[5]) if row[5] is not None else None,
            y_m=float(row[6]) if row[6] is not None else None,
            ego_speed_mps=float(row[7]) if row[7] is not None else None,
            leader_speed_mps=float(row[8]) if row[8] is not None else None,
            relative_speed_mps=float(row[9]) if row[9] is not None else None,
            space_gap_m=float(row[10]) if row[10] is not None else None,
            time_gap_seconds=float(row[11]) if row[11] is not None else None,
            ttc_seconds=float(row[12]) if row[12] is not None else None,
            drac_mps2=float(row[13]) if row[13] is not None else None,
            mdrac_mps2=float(row[14]) if row[14] is not None else None,
            brake_rate_mps2=float(row[15]) if row[15] is not None else None,
            source_kind=str(row[16]) if row[16] is not None else None,
            quality_flags=_json_flags(row[17], row[18]),
        )
        for row in rows
    ]
    return samples, {
        "total_samples": int(counts[0]),
        "leader_samples": int(counts[1]),
        "ttc_samples": int(counts[2]),
        "candidate_samples": int(counts[3]),
    }


def analysis_signature(
    context: AnalysisContext,
    samples: Sequence[ConflictSample],
    parameters: ConflictParameters,
    unreliable_vehicle_ids: Iterable[int],
) -> str:
    digest = hashlib.sha256()
    digest.update(context.source_signature.encode("utf-8"))
    digest.update(ANALYSIS_METHOD.encode("utf-8"))
    digest.update(json.dumps(parameters.as_dict(), sort_keys=True).encode("utf-8"))
    digest.update(json.dumps(sorted(set(unreliable_vehicle_ids))).encode("utf-8"))
    for row in samples:
        digest.update(
            (
                f"{row.vehicle_id}\t{row.leader_vehicle_id}\t{row.frame_number}\t"
                f"{row.time_seconds:.12g}\t{row.lane_id}\t{row.ttc_seconds!r}\t"
                f"{row.drac_mps2!r}\t{row.mdrac_mps2!r}\t{row.space_gap_m!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def _metric_versions(
    cursor: Any,
    context: AnalysisContext,
    parameters: ConflictParameters,
) -> dict[str, UUID]:
    ids: dict[str, UUID] = {}
    common_threshold = {
        "event_maximum_ttc_seconds": parameters.maximum_ttc_seconds,
        "severity_bins_seconds": [
            parameters.critical_ttc_seconds,
            parameters.high_ttc_seconds,
            parameters.maximum_ttc_seconds,
        ],
    }
    for code, spec in METRIC_SPECS.items():
        threshold = common_threshold if code == "TTC" else {}
        metric_parameters = {
            "analysis_method": ANALYSIS_METHOD,
        }
        if code == "MDRAC":
            metric_parameters["perception_reaction_time_seconds"] = (
                parameters.perception_reaction_time_seconds
            )
        cursor.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,
                 sumo_version,effective_from)
            SELECT definition.id,%s,%s,%s,%s,%s,now()
            FROM analysis.metric_definition AS definition
            WHERE definition.code=%s
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (
                METRIC_VERSION,
                spec["formula"],
                Jsonb(threshold),
                Jsonb(metric_parameters),
                context.sumo_version,
                code,
            ),
        )
        cursor.execute(
            """
            SELECT version.id
            FROM analysis.metric_version AS version
            JOIN analysis.metric_definition AS definition
              ON definition.id=version.metric_definition_id
            WHERE definition.code=%s AND version.version=%s
            """,
            (code, METRIC_VERSION),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"metric_definition 不存在: {code}")
        ids[code] = row[0]
    return ids


def save_analysis(
    connection: Any,
    context: AnalysisContext,
    events: Sequence[ConflictEvent],
    *,
    parameters: ConflictParameters,
    source_signature: str,
    summary: dict[str, Any],
    unreliable_vehicle_ids: Sequence[int],
) -> UUID:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
            (context.run_id,),
        )
        run_status = cursor.fetchone()
        if run_status is None or run_status[0] not in {"qa_required", "approved"}:
            raise ValueError("processing_run 狀態已不允許新增衝突分析")
        cursor.execute(
            "SELECT COALESCE(max(version),0)+1 FROM analysis.conflict_analysis_run WHERE run_id=%s",
            (context.run_id,),
        )
        version = int(cursor.fetchone()[0])
        cursor.execute(
            """
            SELECT COALESCE(max(attempt),0)+1
            FROM core.run_stage WHERE run_id=%s AND name='conflicts'
            """,
            (context.run_id,),
        )
        attempt = int(cursor.fetchone()[0])
        complete_parameters = parameters.as_dict() | {
            "analysis_method": ANALYSIS_METHOD,
            "metric_version": METRIC_VERSION,
            "unreliable_vehicle_ids": list(sorted(set(unreliable_vehicle_ids))),
        }
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'conflicts',3,%s,'running',now())
            """,
            (context.run_id, attempt),
        )
        cursor.execute(
            """
            INSERT INTO analysis.conflict_analysis_run
                (run_id,sumo_run_id,kinematics_run_id,version,status,
                 source_signature,parameters)
            VALUES (%s,%s,%s,%s,'running',%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.sumo_run_id,
                context.kinematics_run_id,
                version,
                source_signature,
                Jsonb(complete_parameters),
            ),
        )
        conflict_run_id = cursor.fetchone()[0]
        metric_ids = _metric_versions(cursor, context, parameters)

        for event in events:
            metadata = {
                "analysis_method": ANALYSIS_METHOD,
                "conflict_analysis_run_id": str(conflict_run_id),
                "sumo_run_id": str(context.sumo_run_id),
                "begin_frame": event.begin_frame,
                "critical_frame": event.critical_frame,
                "end_frame": event.end_frame,
                "duration_seconds": event.duration_seconds,
                "sample_count": len(event.samples),
                "lane_ids": sorted({sample.lane_id for sample in event.samples}),
                "quality_flags": list(event.quality_flags),
                "pet_applicability": "not_applicable_road_section",
            }
            cursor.execute(
                """
                INSERT INTO analysis.conflict_event (
                    conflict_analysis_run_id,run_id,event_type,encounter_type,
                    begin_time_seconds,critical_time_seconds,end_time_seconds,
                    geographic_position,aerial_position,severity,qa_status,
                    source_system,metadata
                ) VALUES (
                    %s,%s,'road_section_vehicle_conflict',%s,%s,%s,%s,
                    (
                        SELECT CASE
                                 WHEN sample.latitude IS NULL OR sample.longitude IS NULL
                                   THEN NULL
                                 ELSE ST_SetSRID(ST_MakePoint(sample.longitude,sample.latitude),4326)
                               END
                        FROM tracking.carlist AS sample
                        WHERE sample.run_id=%s AND sample.flag=%s
                          AND sample.frameid=%s
                    ),
                    CASE WHEN %s IS NULL OR %s IS NULL THEN NULL
                         ELSE ST_MakePoint(%s,%s) END,
                    %s,%s,'sumo',%s
                ) RETURNING id
                """,
                (
                    conflict_run_id,
                    context.run_id,
                    event.encounter_type,
                    event.begin_time_seconds,
                    event.critical_time_seconds,
                    event.end_time_seconds,
                    context.run_id,
                    event.ego_vehicle_id,
                    event.critical_frame,
                    event.x_m,
                    event.y_m,
                    event.x_m,
                    event.y_m,
                    event.severity,
                    event.qa_status,
                    Jsonb(metadata),
                ),
            )
            event_id = cursor.fetchone()[0]
            cursor.executemany(
                """
                INSERT INTO analysis.conflict_participant
                    (event_id,run_id,vehicle_id,role,participant_order)
                VALUES (%s,%s,%s,%s,%s)
                """,
                [
                    (event_id, context.run_id, event.ego_vehicle_id, "ego", 1),
                    (event_id, context.run_id, event.foe_vehicle_id, "foe", 2),
                ],
            )
            cursor.executemany(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,
                     value_time_seconds,quality_flags)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                [
                    (
                        event_id,
                        metric_ids[code],
                        extreme.aggregation,
                        extreme.value,
                        extreme.time_seconds,
                        Jsonb(list(extreme.quality_flags)),
                    )
                    for code, extreme in event.metrics.items()
                ],
            )
            sample_rows = []
            for sample in event.samples:
                for code, spec in METRIC_SPECS.items():
                    value = getattr(sample, str(spec["attribute"]))
                    flags = list(sample.quality_flags)
                    if value is None:
                        flags.append("unavailable")
                    sample_rows.append(
                        (
                            event_id,
                            metric_ids[code],
                            sample.frame_number,
                            sample.time_seconds,
                            value,
                            Jsonb(sorted(set(flags))),
                        )
                    )
            cursor.executemany(
                """
                INSERT INTO analysis.conflict_metric_sample
                    (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                sample_rows,
            )

        final_summary = dict(summary)
        final_summary["metric_version_ids"] = {
            code: str(value) for code, value in metric_ids.items()
        }
        final_summary["conflict_analysis_run_id"] = str(conflict_run_id)
        final_summary["version"] = version
        cursor.execute(
            """
            UPDATE analysis.conflict_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(final_summary), conflict_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("無法完成 conflict_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='conflicts' AND attempt=%s AND status='running'
            """,
            (Jsonb(final_summary), context.run_id, attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("無法完成 conflicts run_stage")
    return conflict_run_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="建立版本化道路路段安全衝突事件")
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default="dbname=ssas user=ssas_app host=127.0.0.1",
        help="PostgreSQL DSN",
    )
    parser.add_argument("--password", help="PostgreSQL password；省略時不會寫入命令或筆記")
    parser.add_argument("--prompt-password", action="store_true")
    parser.add_argument("--maximum-ttc", type=float, default=1.5)
    parser.add_argument("--critical-ttc", type=float, default=0.5)
    parser.add_argument("--high-ttc", type=float, default=1.0)
    parser.add_argument("--maximum-frame-gap", type=int, default=1)
    parser.add_argument("--maximum-time-gap", type=float, default=0.5)
    parser.add_argument("--minimum-duration", type=float, default=0.5)
    parser.add_argument("--near-zero-gap", type=float, default=0.5)
    parser.add_argument("--extreme-drac", type=float, default=15.0)
    parser.add_argument("--ttc-resolution", type=float, default=0.1)
    parser.add_argument("--perception-reaction-time", type=float, default=1.0)
    parser.add_argument(
        "--unreliable-vehicle-id",
        action="append",
        type=int,
        default=[],
        help="已知 identity 問題車輛；可重複指定，只加 QA flag、不刪除事件",
    )
    parser.add_argument("--dry-run", action="store_true", help="只計算摘要，不寫入資料庫")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    parameters = ConflictParameters(
        maximum_ttc_seconds=arguments.maximum_ttc,
        critical_ttc_seconds=arguments.critical_ttc,
        high_ttc_seconds=arguments.high_ttc,
        maximum_frame_gap=arguments.maximum_frame_gap,
        maximum_time_gap_seconds=arguments.maximum_time_gap,
        minimum_duration_seconds=arguments.minimum_duration,
        near_zero_gap_m=arguments.near_zero_gap,
        extreme_drac_mps2=arguments.extreme_drac,
        ttc_resolution_seconds=arguments.ttc_resolution,
        perception_reaction_time_seconds=arguments.perception_reaction_time,
    )
    parameters.validate()
    password = arguments.password
    if arguments.prompt_password:
        password = getpass.getpass("PostgreSQL password: ")
    try:
        with connect(arguments.postgres_dsn, password) as connection:
            context = load_context(connection, arguments.run_id)
            samples, input_counts = load_candidate_samples(
                connection, context, parameters.maximum_ttc_seconds
            )
            events = group_conflict_events(
                samples,
                parameters=parameters,
                unreliable_vehicle_ids=arguments.unreliable_vehicle_id,
            )
            summary = summarize(events) | {
                "run_id": str(context.run_id),
                "sumo_run_id": str(context.sumo_run_id),
                "analysis_method": ANALYSIS_METHOD,
                "parameters": parameters.as_dict(),
                "input_counts": input_counts,
            }
            signature = analysis_signature(
                context,
                samples,
                parameters,
                arguments.unreliable_vehicle_id,
            )
            summary["source_signature"] = signature
            if not arguments.dry_run:
                conflict_run_id = save_analysis(
                    connection,
                    context,
                    events,
                    parameters=parameters,
                    source_signature=signature,
                    summary=summary,
                    unreliable_vehicle_ids=arguments.unreliable_vehicle_id,
                )
                summary["conflict_analysis_run_id"] = str(conflict_run_id)
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

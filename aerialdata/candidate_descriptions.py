#!/usr/bin/env python3
"""Generate short, deterministic zh-TW descriptions for conflict candidates.

The text is a derived presentation field.  Every sentence is rendered from
stored numeric inputs and explicit validation states; no language model or
probabilistic text generation is involved.
"""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
from collections import defaultdict
from typing import Any, Sequence
from uuid import UUID

from psycopg.rows import dict_row

from conflict_point import observed_conflict_point
from conflicts import connect


TEMPLATE_VERSION = "conflict-calculation-description-zh-TW-v1"
METRIC_CODES = ("TTC", "PET", "PPET", "SGAP", "TGAP", "DRAC", "MDRAC", "BR")
SEVERITY_LABELS = {
    "critical": "極高",
    "high": "高",
    "moderate": "中度",
}
QA_SENTENCES = {
    "approved": "人工審查已通過本事件。",
    "rejected": "人工審查已排除本事件。",
    "needs_review": "本事件的品質旗標要求人工複核。",
    "pending": "本事件目前等待人工審查。",
}


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _number(value: Any, digits: int = 3) -> str:
    return f"{float(value):.{digits}f}"


def _vehicle(vehicle_id: Any) -> str:
    return f"V{int(vehicle_id):04d}"


def _metric_value(metrics: dict[str, dict[str, Any]], code: str) -> Any:
    item = metrics.get(code) or {}
    return item.get("value")


def qa_sentence(qa_status: str) -> str:
    return QA_SENTENCES.get(qa_status, f"本事件的人工審查狀態為 {qa_status}。")


def conclusion_sentence(*, geometry_valid: bool, qa_status: str) -> str:
    if geometry_valid and qa_status != "rejected":
        return "本事件屬於最終有效衝突。"
    return "本事件不屬於最終有效衝突。"


def build_description(event: dict[str, Any]) -> str:
    """Render one compact multiline explanation entirely from supplied facts."""
    severity = SEVERITY_LABELS.get(str(event.get("severity")), str(event.get("severity")))
    metrics = event.get("metrics") or {}
    ttc_source = event.get("ttc_source") or {}
    geometry = event.get("geometry") or {}
    pet = event.get("pet") or {}
    ppet = event.get("ppet") or {}
    tolerance = float(geometry.get("tolerance_m") or 1.0)

    lines = [f"系統將本事件列為 TTC {severity}候選事件。"]

    ttc = _metric_value(metrics, "TTC")
    gap = ttc_source.get("physical_gap_m")
    closing = ttc_source.get("closing_speed_mps")
    critical_time = event.get("critical_time_seconds")
    ego = event.get("ego_vehicle_id")
    foe = event.get("foe_vehicle_id")
    if all(_finite(value) for value in (critical_time, gap, closing, ttc)):
        lines[0] += (
            f"臨界時刻為 {_number(critical_time)} 秒，{_vehicle(ego)} 與 {_vehicle(foe)} 的實體車尾間距為 {_number(gap)} m，接近速度為 {_number(closing)} m/s。"
        )
        lines.append(
            f"TTC 按照 {_number(gap)} ÷ {_number(closing)} 計算，結果為 {_number(ttc)} 秒。"
        )
    elif _finite(ttc):
        lines.append(f"事件最低 TTC 為 {_number(ttc)} 秒。")
    else:
        lines.append("本事件沒有可用的 TTC 數值。")

    sgap = _metric_value(metrics, "SGAP")
    tgap = _metric_value(metrics, "TGAP")
    lines.append(
        (
            f"SGAP {_number(sgap)} m＝前車車尾位置－後車車頭位置"
            if _finite(sgap)
            else "SGAP 沒有可用數值"
        )
        + "；"
        + (
            f"TGAP {_number(tgap)} 秒＝SGAP÷後車速度。"
            if _finite(tgap)
            else "TGAP 沒有可用數值。"
        )
    )

    drac = _metric_value(metrics, "DRAC")
    mdrac = _metric_value(metrics, "MDRAC")
    br = _metric_value(metrics, "BR")
    dynamic_parts = [
        (
            f"DRAC {_number(drac)} m/s²＝接近速度²÷(2×SGAP)"
            if _finite(drac)
            else "DRAC 沒有可用數值"
        ),
        (
            f"MDRAC {_number(mdrac)} m/s²＝接近速度÷[2×(TTC－1秒)]"
            if _finite(mdrac)
            else "MDRAC 沒有可用數值"
        ),
        (
            f"BR {_number(br)} m/s²＝速度下降量÷時間"
            if _finite(br)
            else "BR 沒有可用數值"
        ),
    ]
    lines.append("；".join(dynamic_parts) + "。")

    if pet.get("applicability") in {"computed", "overlapping_occupancy"} and _finite(
        pet.get("pet_seconds")
    ):
        pet_text = f"PET {_number(pet['pet_seconds'])} 秒＝後車抵達時間－前車離開時間"
    else:
        pet_text = "PET 對本事件不適用"
    if ppet.get("applicability") in {"computed", "predicted_occupancy_overlap"} and _finite(
        ppet.get("minimum_ppet_seconds")
    ):
        ppet_text = f"PPET {_number(ppet['minimum_ppet_seconds'])} 秒＝預測抵達與離開時間差"
    else:
        ppet_text = "PPET 對本事件不適用"
    lines.append(f"{pet_text}；{ppet_text}。")

    if geometry.get("valid"):
        separation = geometry.get("path_separation_m")
        if _finite(separation):
            lines.append(
                f"兩車軌跡最近距離為 {_number(separation)} m，位於 {_number(tolerance)} m 的空間容許值內，本事件通過 conflict-point 幾何驗證。"
            )
        else:
            lines.append("兩車軌跡到達同一觀測位置，本事件通過 conflict-point 幾何驗證。")
    else:
        separation = geometry.get("minimum_path_separation_m")
        if _finite(separation):
            lines.append(
                f"兩車軌跡最近距離為 {_number(separation)} m，超過 {_number(tolerance)} m 的空間容許值，本事件未通過 conflict-point 幾何驗證。"
            )
        else:
            lines.append("兩車軌跡未形成有效共同觀測位置，本事件未通過 conflict-point 幾何驗證。")

    flags = set(event.get("quality_flags") or ())
    resolution = event.get("ttc_resolution_seconds")
    if "ttc_below_method_resolution" in flags and _finite(resolution):
        lines.append(
            f"TTC 低於 {_number(resolution)} 秒的方法解析度，系統將此數值標記為需要複核。"
        )

    qa_status = str(event.get("qa_status") or "pending")
    lines.append(qa_sentence(qa_status))
    lines.append(
        conclusion_sentence(
            geometry_valid=bool(geometry.get("valid")),
            qa_status=qa_status,
        )
    )
    return "\n".join(lines)


def _load_context(connection: Any, run_id: UUID) -> dict[str, Any]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id,run_id,kinematics_run_id,version,parameters
            FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise ValueError(f"找不到成功的衝突分析：{run_id}")
    return row


def _load_events(connection: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT event.id,event.run_id,event.begin_time_seconds,
                   event.critical_time_seconds,event.end_time_seconds,
                   event.severity,event.qa_status,event.metadata,
                   ST_X(event.aerial_position) AS seed_x,
                   ST_Y(event.aerial_position) AS seed_y,
                   ego.vehicle_id AS ego_vehicle_id,
                   foe.vehicle_id AS foe_vehicle_id
            FROM analysis.conflict_event AS event
            LEFT JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            LEFT JOIN analysis.conflict_participant AS foe
              ON foe.event_id=event.id AND foe.role='foe'
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.critical_time_seconds,event.id
            """,
            (context["id"],),
        )
        events = cursor.fetchall()

        cursor.execute(
            """
            SELECT DISTINCT ON (metric.event_id,definition.code)
                   metric.event_id,definition.code,metric.value,
                   metric.aggregation,metric.value_time_seconds,
                   metric.quality_flags,version.version
            FROM analysis.conflict_metric_value AS metric
            JOIN analysis.metric_version AS version
              ON version.id=metric.metric_version_id
            JOIN analysis.metric_definition AS definition
              ON definition.id=version.metric_definition_id
            JOIN analysis.conflict_event AS event ON event.id=metric.event_id
            WHERE event.conflict_analysis_run_id=%s
              AND definition.code=ANY(%s)
            ORDER BY metric.event_id,definition.code,
                     version.effective_from DESC NULLS LAST,version.version DESC
            """,
            (context["id"], ["TTC", "SGAP", "TGAP", "DRAC", "MDRAC", "BR"]),
        )
        metric_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT event.id AS event_id,sample.physical_gap_m,
                   sample.closing_speed_mps,sample.ego_speed_mps,
                   sample.leader_speed_mps,sample.frame_number,
                   sample.time_seconds
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            JOIN analysis.conflict_participant AS foe
              ON foe.event_id=event.id AND foe.role='foe'
            JOIN analysis.road_section_ttc_sample AS sample
              ON sample.ttc_analysis_run_id=(event.metadata->>'ttc_analysis_run_id')::uuid
             AND sample.vehicle_id=ego.vehicle_id
             AND sample.leader_vehicle_id=foe.vehicle_id
             AND sample.frame_number=(event.metadata->>'critical_frame')::bigint
            WHERE event.conflict_analysis_run_id=%s
            """,
            (context["id"],),
        )
        ttc_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT result.source_event_id AS event_id,result.geometry_valid,
                   result.path_separation_m,result.pet_seconds,
                   result.applicability,result.quality_flags
            FROM analysis.conflict_pet_result AS result
            JOIN analysis.pet_analysis_run AS analysis
              ON analysis.id=result.pet_analysis_run_id
            WHERE analysis.id=(
                SELECT id FROM analysis.pet_analysis_run
                WHERE source_conflict_analysis_run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
            )
            """,
            (context["id"],),
        )
        pet_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT result.source_event_id AS event_id,result.geometry_valid,
                   result.path_separation_m,result.minimum_ppet_seconds,
                   result.applicability,result.quality_flags
            FROM analysis.conflict_ppet_result AS result
            JOIN analysis.ppet_analysis_run AS analysis
              ON analysis.id=result.ppet_analysis_run_id
            WHERE analysis.id=(
                SELECT id FROM analysis.ppet_analysis_run
                WHERE source_conflict_analysis_run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
            )
            """,
            (context["id"],),
        )
        ppet_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT event.id AS event_id,participant.vehicle_id,
                   participant.participant_order,kinematics.time_seconds,
                   kinematics.x_smooth_m AS x,kinematics.y_smooth_m AS y
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS participant
              ON participant.event_id=event.id
            JOIN analysis.kinematics_sample AS kinematics
              ON kinematics.kinematics_run_id=%s
             AND kinematics.run_id=participant.run_id
             AND kinematics.vehicle_id=participant.vehicle_id
            WHERE event.conflict_analysis_run_id=%s
              AND kinematics.time_seconds BETWEEN
                  GREATEST(0.0,event.begin_time_seconds-%s)
                  AND event.end_time_seconds+%s
            ORDER BY event.id,participant.participant_order,
                     kinematics.time_seconds,kinematics.frame_number
            """,
            (context["kinematics_run_id"], context["id"], 3.0, 3.0),
        )
        trajectory_rows = cursor.fetchall()

    metrics: dict[UUID, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in metric_rows:
        metrics[row["event_id"]][row["code"]] = row
    ttc_sources = {row["event_id"]: row for row in ttc_rows}
    pets = {row["event_id"]: row for row in pet_rows}
    ppets = {row["event_id"]: row for row in ppet_rows}
    trajectories: dict[UUID, dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in trajectory_rows:
        trajectories[row["event_id"]][str(row["vehicle_id"])].append(row)

    parameters = context.get("parameters") or {}
    tolerance = float(parameters.get("conflict_point_tolerance_m") or 1.0)
    resolution = float(parameters.get("ttc_resolution_seconds") or 0.1)
    result = []
    for event in events:
        metadata = event.get("metadata") or {}
        stored_geometry = metadata.get("conflict_point_geometry")
        seed_x, seed_y = event.get("seed_x"), event.get("seed_y")
        if isinstance(stored_geometry, dict) and "valid" in stored_geometry:
            geometry = dict(stored_geometry)
        elif _finite(seed_x) and _finite(seed_y):
            geometry = observed_conflict_point(
                (float(seed_x), float(seed_y)),
                list(trajectories[event["id"]].values())[0]
                if trajectories[event["id"]]
                else [],
                list(trajectories[event["id"]].values())[1]
                if len(trajectories[event["id"]]) > 1
                else [],
                tolerance_m=tolerance,
            )
        else:
            geometry = {
                "valid": False,
                "reason": "missing_seed_or_participant_trajectory",
                "tolerance_m": tolerance,
            }
        result.append(
            event
            | {
                "metrics": metrics[event["id"]],
                "ttc_source": ttc_sources.get(event["id"], {}),
                "pet": pets.get(event["id"], {}),
                "ppet": ppets.get(event["id"], {}),
                "geometry": geometry,
                "quality_flags": metadata.get("quality_flags") or [],
                "ttc_resolution_seconds": resolution,
            }
        )
    return result


def generate(
    connection: Any,
    run_id: UUID,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    context = _load_context(connection, run_id)
    events = _load_events(connection, context)
    descriptions = [(event["id"], build_description(event)) for event in events]
    if not dry_run:
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                UPDATE analysis.conflict_event
                SET calculation_description=%s
                WHERE id=%s AND conflict_analysis_run_id=%s
                """,
                [
                    (description, event_id, context["id"])
                    for event_id, description in descriptions
                ],
            )
        connection.commit()
    return {
        "run_id": str(run_id),
        "conflict_analysis_run_id": str(context["id"]),
        "conflict_analysis_version": context["version"],
        "template_version": TEMPLATE_VERSION,
        "candidate_total": len(events),
        "description_total": len(descriptions),
        "dry_run": dry_run,
        "example": descriptions[0][1] if descriptions else None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="產生候選事件計算說明")
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get(
            "SSAS_DATABASE_DSN", "dbname=ssas user=ssas_app host=127.0.0.1"
        ),
    )
    parser.add_argument("--password")
    parser.add_argument(
        "--postgres-password-env", default="SSAS_LOCAL_POSTGRES_PASSWORD"
    )
    parser.add_argument("--prompt-password", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    password = arguments.password or os.environ.get(arguments.postgres_password_env)
    if arguments.prompt_password:
        password = getpass.getpass("PostgreSQL password: ")
    with connect(arguments.postgres_dsn, password) as connection:
        summary = generate(connection, arguments.run_id, dry_run=arguments.dry_run)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

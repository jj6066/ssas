"""Read-only queries for the surrogate-safety metric workspace."""

from __future__ import annotations

from math import ceil, isfinite
from uuid import UUID

from fastapi import Depends, HTTPException, Query


METRIC_CODES = ("TTC", "PET", "PPET", "TGAP", "SGAP", "DRAC", "MDRAC", "BR")
GENERIC_METRIC_CODES = tuple(code for code in METRIC_CODES if code not in {"PET", "PPET"})
OPERATORS = {
    "lt": "<",
    "lte": "<=",
    "gt": ">",
    "gte": ">=",
}


def _histogram(values: list[float], bin_count: int = 8) -> list[dict]:
    if not values:
        return []
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        return [{"lower": minimum, "upper": maximum, "count": len(values)}]
    width = (maximum - minimum) / bin_count
    counts = [0] * bin_count
    for value in values:
        index = min(int((value - minimum) / width), bin_count - 1)
        counts[index] += 1
    return [
        {
            "lower": minimum + index * width,
            "upper": minimum + (index + 1) * width,
            "count": count,
        }
        for index, count in enumerate(counts)
    ]


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _normalise_registry(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {
        "code": row["code"],
        "name": row["name"],
        "unit": row["unit"],
        "danger_direction": row["danger_direction"],
        "applicable_encounters": row["applicable_encounters"] or [],
        "source_system": row["source_system"],
        "validation_status": row["validation_status"],
        "description": row["description"],
        "metric_version_id": row["metric_version_id"],
        "version": row["version"],
        "formula": row["formula"],
        "threshold": row["threshold"] or {},
        "parameters": row["parameters"] or {},
        "sumo_version": row["sumo_version"],
        "available_values": int(row.get("available_values") or 0),
        "total_events": int(row.get("total_events") or 0),
        "research_only": row["code"] == "MDRAC",
        "analysis_run_id": row.get("analysis_run_id"),
        "analysis_method": row.get("analysis_method"),
        "analysis_summary": row.get("analysis_summary") or {},
    }


def register_surrogate_routes(app, pool, current_user, authorized_run) -> None:
    @app.get("/api/runs/{run_id}/surrogate-safety")
    def surrogate_safety(
        run_id: UUID,
        user: dict = Depends(current_user),
        metric_code: str = Query(default="TTC", max_length=16),
        operator: str | None = Query(default=None, max_length=4),
        threshold: float | None = Query(default=None),
        qa_status: str | None = Query(default=None, max_length=40),
        encounter_type: str | None = Query(default=None, max_length=80),
        start_time: float | None = Query(default=None, ge=0),
        end_time: float | None = Query(default=None, ge=0),
        limit: int = Query(default=6, ge=1, le=50),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        metric_code = metric_code.upper()
        if metric_code not in METRIC_CODES:
            raise HTTPException(status_code=422, detail="不支援的替代安全指標")
        if operator is not None and operator not in OPERATORS:
            raise HTTPException(status_code=422, detail="不支援的比較方式")
        if (operator is None) != (threshold is None):
            raise HTTPException(status_code=422, detail="比較方式與查詢門檻必須同時提供")
        if start_time is not None and end_time is not None and start_time > end_time:
            raise HTTPException(status_code=422, detail="開始時間不得晚於結束時間")

        with pool.connection() as conn, conn.cursor() as cur:
            run = authorized_run(cur, user["id"], run_id)
            cur.execute(
                """
                SELECT id,run_id,sumo_run_id,kinematics_run_id,version,status,
                       parameters,summary,source_signature,started_at,finished_at
                FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (run_id,),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(status_code=404, detail="此 Run 尚未建立安全衝突分析")

            cur.execute(
                """
                SELECT definition.code,definition.name,definition.unit,
                       definition.danger_direction,definition.applicable_encounters,
                       definition.source_system,definition.validation_status,
                       definition.description,version.id AS metric_version_id,
                       version.version,version.formula,version.threshold,
                       version.parameters,version.sumo_version,
                       count(*) FILTER (WHERE value.value IS NOT NULL)::integer AS available_values,
                       count(*)::integer AS total_events
                FROM analysis.conflict_event AS event
                JOIN analysis.conflict_metric_value AS value ON value.event_id=event.id
                JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
                JOIN analysis.metric_definition AS definition
                  ON definition.id=version.metric_definition_id
                WHERE event.conflict_analysis_run_id=%s
                  AND definition.code=ANY(%s)
                  AND version.id=(
                      SELECT newest.id
                      FROM analysis.metric_version AS newest
                      WHERE newest.metric_definition_id=definition.id
                        AND EXISTS (
                            SELECT 1
                            FROM analysis.conflict_metric_value AS newest_value
                            JOIN analysis.conflict_event AS newest_event
                              ON newest_event.id=newest_value.event_id
                            WHERE newest_value.metric_version_id=newest.id
                              AND newest_event.conflict_analysis_run_id=%s
                        )
                      ORDER BY newest.effective_from DESC NULLS LAST,newest.id DESC
                      LIMIT 1
                  )
                GROUP BY definition.code,definition.name,definition.unit,
                         definition.danger_direction,definition.applicable_encounters,
                         definition.source_system,definition.validation_status,
                         definition.description,version.id,version.version,
                         version.formula,version.threshold,version.parameters,
                         version.sumo_version
                ORDER BY array_position(%s::text[],definition.code)
                """,
                (
                    analysis["id"], list(GENERIC_METRIC_CODES), analysis["id"],
                    list(METRIC_CODES),
                ),
            )
            options = [_normalise_registry(row) for row in cur.fetchall()]

            for specialized_code, run_table, result_table, value_column in (
                ("PET", "pet_analysis_run", "conflict_pet_result", "pet_seconds"),
                ("PPET", "ppet_analysis_run", "conflict_ppet_result", "minimum_ppet_seconds"),
            ):
                cur.execute(
                    f"""
                    SELECT definition.code,definition.name,definition.unit,
                           definition.danger_direction,definition.applicable_encounters,
                           definition.source_system,definition.validation_status,
                           definition.description,version.id AS metric_version_id,
                           version.version,version.formula,version.threshold,
                           version.parameters,version.sumo_version,
                           metric_run.id AS analysis_run_id,
                           metric_run.method AS analysis_method,
                           metric_run.summary AS analysis_summary,
                           count(*) FILTER (WHERE result.{value_column} IS NOT NULL)::integer
                               AS available_values,
                           count(*)::integer AS total_events
                    FROM analysis.{run_table} AS metric_run
                    JOIN analysis.{result_table} AS result
                      ON result.{specialized_code.lower()}_analysis_run_id=metric_run.id
                    JOIN analysis.metric_version AS version
                      ON version.id=metric_run.metric_version_id
                    JOIN analysis.metric_definition AS definition
                      ON definition.id=version.metric_definition_id
                    WHERE metric_run.run_id=%s
                      AND metric_run.status='succeeded'
                      AND metric_run.source_conflict_analysis_run_id=%s
                      AND metric_run.id=(
                          SELECT latest.id
                          FROM analysis.{run_table} AS latest
                          WHERE latest.run_id=%s
                            AND latest.status='succeeded'
                            AND latest.source_conflict_analysis_run_id=%s
                          ORDER BY latest.version DESC
                          LIMIT 1
                      )
                    GROUP BY definition.code,definition.name,definition.unit,
                             definition.danger_direction,definition.applicable_encounters,
                             definition.source_system,definition.validation_status,
                             definition.description,version.id,version.version,
                             version.formula,version.threshold,version.parameters,
                             version.sumo_version,metric_run.id,metric_run.method,
                             metric_run.summary
                    """,
                    (run_id, analysis["id"], run_id, analysis["id"]),
                )
                specialized = _normalise_registry(cur.fetchone())
                if specialized:
                    options.append(specialized)
            options.sort(key=lambda item: METRIC_CODES.index(item["code"]))
            registry = next((item for item in options if item["code"] == metric_code), None)
            if registry is None:
                return {
                    "run": run,
                    "analysis": analysis,
                    "metric_options": options,
                    "metric": None,
                    "summary": {
                        "total_events": 0,
                        "available_values": 0,
                        "unavailable_values": 0,
                        "matched_records": 0,
                    },
                    "histogram": [],
                    "records": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                }

            base_clauses = ["event.conflict_analysis_run_id=%s"]
            base_parameters: list[object] = [analysis["id"]]
            if qa_status:
                base_clauses.append("event.qa_status=%s")
                base_parameters.append(qa_status)
            if encounter_type:
                base_clauses.append("event.encounter_type=%s")
                base_parameters.append(encounter_type)
            if start_time is not None:
                base_clauses.append("event.critical_time_seconds>=%s")
                base_parameters.append(start_time)
            if end_time is not None:
                base_clauses.append("event.critical_time_seconds<=%s")
                base_parameters.append(end_time)
            base_where = " AND ".join(base_clauses)

            if metric_code == "PET":
                value_expression = "value.pet_seconds"
                source_id = registry["analysis_run_id"]
                value_join = """
                    {join_type} analysis.conflict_pet_result AS value
                      ON value.source_event_id=event.id
                     AND value.pet_analysis_run_id=%s
                """
                value_projection = """
                    value.pet_seconds AS value,'event_value'::text AS aggregation,
                    NULL::double precision AS value_time_seconds,value.quality_flags,
                    value.applicability,value.within_threshold,
                    NULL::boolean AS overlap_at_minimum,
                    value.encroaching_vehicle_id,value.subsequent_vehicle_id,
                    value.calculation_description,value.calculation_inputs
                """
            elif metric_code == "PPET":
                value_expression = "value.minimum_ppet_seconds"
                source_id = registry["analysis_run_id"]
                value_join = """
                    {join_type} analysis.conflict_ppet_result AS value
                      ON value.source_event_id=event.id
                     AND value.ppet_analysis_run_id=%s
                """
                value_projection = """
                    value.minimum_ppet_seconds AS value,'min'::text AS aggregation,
                    value.minimum_ppet_time_seconds AS value_time_seconds,
                    value.quality_flags,value.applicability,value.within_threshold,
                    value.overlap_at_minimum,
                    value.minimum_predicted_first_vehicle_id AS encroaching_vehicle_id,
                    value.minimum_predicted_subsequent_vehicle_id AS subsequent_vehicle_id,
                    value.calculation_description,value.calculation_inputs
                """
            else:
                value_expression = "value.value"
                source_id = registry["metric_version_id"]
                value_join = """
                    {join_type} analysis.conflict_metric_value AS value
                      ON value.event_id=event.id AND value.metric_version_id=%s
                """
                value_projection = """
                    value.value,value.aggregation,value.value_time_seconds,
                    value.quality_flags,NULL::text AS applicability,
                    NULL::boolean AS within_threshold,
                    NULL::boolean AS overlap_at_minimum,
                    NULL::bigint AS encroaching_vehicle_id,
                    NULL::bigint AS subsequent_vehicle_id,
                    value.calculation_description,value.calculation_inputs
                """

            value_clauses = [*base_clauses, f"{value_expression} IS NOT NULL"]
            value_parameters = list(base_parameters)
            record_clauses = list(base_clauses)
            record_parameters = list(base_parameters)
            if operator is not None and threshold is not None:
                value_clauses.append(f"{value_expression} {OPERATORS[operator]} %s")
                value_parameters.append(threshold)
                record_clauses.extend([
                    f"{value_expression} IS NOT NULL",
                    f"{value_expression} {OPERATORS[operator]} %s",
                ])
                record_parameters.append(threshold)
            value_where = " AND ".join(value_clauses)
            record_where = " AND ".join(record_clauses)

            cur.execute(
                f"""
                SELECT count(*)::integer AS total_events,
                       count({value_expression})::integer AS available_values
                FROM analysis.conflict_event AS event
                {value_join.format(join_type="LEFT JOIN")}
                WHERE {base_where}
                """,
                [source_id, *base_parameters],
            )
            coverage = cur.fetchone()

            cur.execute(
                f"""
                SELECT {value_expression} AS value
                FROM analysis.conflict_event AS event
                {value_join.format(join_type="JOIN")}
                WHERE {value_where}
                ORDER BY {value_expression}
                """,
                [source_id, *value_parameters],
            )
            values = [float(row["value"]) for row in cur.fetchall() if isfinite(float(row["value"]))]

            cur.execute(
                f"""
                SELECT count(*)::integer AS total
                FROM analysis.conflict_event AS event
                {value_join.format(join_type="LEFT JOIN")}
                WHERE {record_where}
                """,
                [source_id, *record_parameters],
            )
            record_total = int(cur.fetchone()["total"] or 0)

            direction = registry["danger_direction"]
            order_sql = f"{value_expression} ASC NULLS LAST" if direction == "lower" else f"{value_expression} DESC NULLS LAST"
            cur.execute(
                f"""
                SELECT event.id,event.critical_time_seconds,event.encounter_type,
                       event.severity,event.qa_status,event.metadata,
                       {value_projection},
                       COALESCE(participants.items,'[]'::jsonb) AS participants
                FROM analysis.conflict_event AS event
                {value_join.format(join_type="LEFT JOIN")}
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'vehicle_id',participant.vehicle_id,
                            'role',participant.role,
                            'participant_order',participant.participant_order
                        ) ORDER BY participant.participant_order,participant.vehicle_id
                    ) AS items
                    FROM analysis.conflict_participant AS participant
                    WHERE participant.event_id=event.id
                ) AS participants ON true
                WHERE {record_where}
                ORDER BY {order_sql},event.critical_time_seconds,event.id
                LIMIT %s OFFSET %s
                """,
                [source_id, *record_parameters, limit, offset],
            )
            records = []
            for row in cur.fetchall():
                metadata = row.pop("metadata") or {}
                row["critical_frame"] = metadata.get("critical_frame")
                row["lane_ids"] = metadata.get("lane_ids") or []
                records.append(row)

            total_events = int(coverage["total_events"] or 0)
            available_values = int(coverage["available_values"] or 0)
            summary = {
                "total_events": total_events,
                "available_values": available_values,
                "unavailable_values": total_events - available_values,
                "matched_records": len(values),
                "minimum": min(values) if values else None,
                "maximum": max(values) if values else None,
                "mean": sum(values) / len(values) if values else None,
                "median": _percentile(values, 0.5),
                "p05": _percentile(values, 0.05),
                "p95": _percentile(values, 0.95),
                "pages": ceil(record_total / limit) if record_total else 0,
            }
            return {
                "run": run,
                "analysis": analysis,
                "metric_options": options,
                "metric": registry,
                "query": {
                    "operator": operator,
                    "threshold": threshold,
                    "qa_status": qa_status,
                    "encounter_type": encounter_type,
                    "start_time": start_time,
                    "end_time": end_time,
                },
                "summary": summary,
                "histogram": _histogram(values),
                "records": records,
                "total": record_total,
                "limit": limit,
                "offset": offset,
            }

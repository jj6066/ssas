from __future__ import annotations

from pathlib import Path

import subprocess

import report_artifacts
from report_artifacts import build_html, generate_figures


def sample_data() -> dict:
    return {
        "generated_at": "2026-09-11T00:00:00+08:00",
        "context": {
            "site_name": "測試路段",
            "project_name": "測試影片",
            "run_id": "00000000-0000-0000-0000-000000000001",
            "source_filename": "input.mp4",
            "width": 1920,
            "height": 1080,
            "fps": 30.0,
            "duration_seconds": 60.0,
            "frame_count": 1800,
            "size_bytes": 1000000,
            "time_source": "container",
        },
        "analyses": {
            "traffic": {"version": 1, "volume": {"crossing_count": 5}},
            "conflicts": {"candidate_total": 2, "geometry_valid_total": 1},
            "ttc": {"version": 1, "source_signature": "a" * 64},
            "pet": {"applicability_counts": {"computed": 1, "geometry_invalid": 1}},
            "ppet": {"applicability_counts": {"computed": 1, "insufficient_prediction": 1}},
            "sgap": {"event_applicability_counts": {"computed": 1, "not_applicable_no_follower_leader_relation": 1}},
            "tgap": {"event_applicability_counts": {"computed": 1, "source_sgap_not_applicable": 1}},
            "drac": {"applicability_counts": {"computed": 1, "no_feasible_single_vehicle_deceleration": 1}},
            "mdrac": {"applicability_counts": {"computed_finite_maximum": 1, "collision_before_reaction_complete": 1}},
            "br": {"event_applicability_counts": {"computed": 2}},
        },
        "vehicle_classes": [{"class_id": 2, "total": 4}],
        "speed_histogram": [{"bucket": 3, "total": 10}],
        "metric_value_counts": [
            {"code": "TTC", "total": 2},
            {"code": "PET", "total": 1},
            {"code": "PPET", "total": 1},
            {"code": "TGAP", "total": 1},
            {"code": "SGAP", "total": 1},
            {"code": "DRAC", "total": 1},
            {"code": "MDRAC", "total": 1},
            {"code": "BR", "total": 2},
        ],
        "metric_values": {
            "TTC": [0.4, 0.9],
            "PET": [0.6],
            "PPET": [0.7],
            "TGAP": [1.1],
            "SGAP": [3.2],
            "DRAC": [4.5],
            "MDRAC": [6.0],
            "BR": [1.5, 2.5],
        },
        "traffic_run": {"version": 1},
        "conflict_run": {"version": 1, "parameters": {"conflict_point_tolerance_m": 1.0}},
        "ttc_run": {"version": 1},
        "calibration": {"version": 1, "aerial_grid_width": 912, "aerial_grid_height": 2520, "grid_meters": 0.03},
        "intervals": [],
        "lanes": [],
        "detection_lines": [],
        "spatial_cells": [],
        "trajectory_samples": [],
        "events": [],
        "valid_events": [],
        "effective_events": [],
        "conflict_totals": {
            "candidate_total": 2,
            "geometry_valid_total": 1,
            "rejected_valid_total": 0,
            "effective_total": 1,
            "effective_qa": {"pending": 1},
            "effective_severity": {"high": 1},
        },
        "stages": [
            {"sequence": 0, "name": "track_oc", "status": "succeeded"}
        ],
    }


def test_generic_report_html_and_figures_are_run_scoped(tmp_path: Path) -> None:
    data = sample_data()
    obsolete_ttc_figure = tmp_path / "figures" / "ttc-distribution.png"
    obsolete_ttc_figure.parent.mkdir(parents=True)
    obsolete_ttc_figure.write_bytes(b"obsolete")
    figures = generate_figures(data, tmp_path)
    assert not obsolete_ttc_figure.exists()
    assert {path.name for path in figures} == {
        "cover-aerial.jpg",
        "road-schematic.png",
        "traffic-volume-speed.png",
        "direction-operations.png",
        "vehicle-classes.png",
        "vehicle-trajectories.png",
        "spatial-speed.png",
        "conflict-funnel.png",
        "conflict-timeline.png",
        "conflict-birdseye.png",
        "safety-metric-distributions.png",
        "tolerance-sensitivity.png",
    }
    output = tmp_path / "analysis-report.html"
    build_html(data, figures, output)
    text = output.read_text(encoding="utf-8")
    assert "測試路段交通運行與安全衝突分析報告" in text
    assert "技術分析草案" in text
    assert "報告內容" not in text
    assert "判讀順序" not in text
    assert "處理階段稽核" not in text
    assert "參考資料" in text
    assert "1.00 m" in text
    assert "12 限制與結論" in text
    assert "八項替代安全指標事件值分布" in text
    assert "10 安全指標適用性與計算依據" in text
    for metric in ("TTC", "PET", "PPET", "TGAP", "SGAP", "DRAC", "MDRAC", "BR"):
        assert metric in text
    assert "songshan13" not in text


def test_predicted_collision_points_use_backend_coordinates_and_wording(tmp_path: Path) -> None:
    data = sample_data()
    event = {
        "id": "00000000-0000-0000-0000-000000000099",
        "short_id": "CF-00000000",
        "critical_time_seconds": 12.0,
        "severity": "critical",
        "qa_status": "needs_review",
        "ttc_seconds": 0.481,
        "vehicle_ids": [1, 2],
        "conflict_point": {
            "valid": True,
            "x": 7.25,
            "y": 18.5,
            "position_semantics": "predicted_collision_position",
        },
        "participant_tracks": {},
    }
    data["conflict_point_mode"] = "predicted_collision_position"
    data["conflict_run"] = {
        "version": 4,
        "parameters": {"position_semantics": "predicted_collision_position"},
    }
    data["events"] = [event]
    data["valid_events"] = [event]
    data["effective_events"] = [event]
    data["main_events"] = [event]
    data["conflict_totals"] = {
        "candidate_total": 1,
        "geometry_valid_total": 1,
        "rejected_valid_total": 0,
        "effective_total": 1,
        "effective_qa": {"needs_review": 1},
        "effective_severity": {"critical": 1},
    }

    figures = generate_figures(data, tmp_path)
    output = tmp_path / "predicted-analysis-report.html"
    build_html(data, figures, output)
    text = output.read_text(encoding="utf-8")

    assert "OBB 預測接觸位置" in text
    assert "不在報告端翻轉或平移" in text
    assert "碰撞點 X/Y m" in text
    assert "7.25 / 18.50" in text
    assert "Conflict point 點位可用性" in text


def test_libreoffice_conversion_uses_headless_vcl_without_display(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "report.html"
    source.write_text("<html><body>report</body></html>", encoding="utf-8")
    captured: dict[str, object] = {}

    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(report_artifacts.shutil, "which", lambda _: "/usr/bin/libreoffice")

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["environment"] = kwargs["env"]
        (tmp_path / "report.docx").write_bytes(b"docx")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(report_artifacts.subprocess, "run", fake_run)

    result = report_artifacts._libreoffice_convert(source, tmp_path, "docx")

    assert result == tmp_path / "report.docx"
    environment = captured["environment"]
    assert isinstance(environment, dict)
    assert environment["SAL_USE_VCLPLUGIN"] == "svp"
    assert "DISPLAY" not in environment
    assert "--headless" in captured["command"]

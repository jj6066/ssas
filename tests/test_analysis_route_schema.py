from pathlib import Path


def test_project_analysis_query_uses_the_calibration_schema_column() -> None:
    source = (Path(__file__).resolve().parents[1] / "backend/ssas_api/main.py").read_text(
        encoding="utf-8"
    )

    assert "calibration.homography_matrix AS homography_image_to_ground" in source
    assert "calibration.homography_image_to_ground," not in source

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def test_active_writing_services_use_runtime_user_placeholders() -> None:
    for name in (
        "ssas-api.service",
        "ssas-analysis-worker.service",
        "ssas-calibration-worker.service",
        "ssas-thumbnail-backfill.service",
    ):
        source = (DEPLOY / name).read_text(encoding="utf-8")
        assert "User=@SSAS_RUNTIME_USER@" in source
        assert "Group=@SSAS_RUNTIME_GROUP@" in source
        assert "User=www-data" not in source
        assert "User=eric" not in source


def test_activation_renders_runtime_user_templates() -> None:
    source = (DEPLOY / "activate-integrated-layout.sh").read_text(encoding="utf-8")
    assert 'RUNTIME_USER="${SSAS_RUNTIME_USER:-${SUDO_USER:-}}"' in source
    assert "render_unit" in source
    assert "@SSAS_RUNTIME_HOME@" in (DEPLOY / "ssas-api.service").read_text(
        encoding="utf-8"
    )

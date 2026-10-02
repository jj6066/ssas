import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("SSAS_DATABASE_DSN", "postgresql://unused")
os.environ.setdefault("SSAS_JWT_SECRET", "x" * 32)
os.environ.setdefault("SSAS_OTP_SECRET", "y" * 32)

from ssas_api.main import (  # noqa: E402
    _move_site_directories_to_trash,
    _restore_site_directories_from_trash,
    _site_directory,
)


def test_site_directories_move_to_exact_server_trash_and_restore() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        case_root = root / "trans"
        hls_root = root / "hls"
        casename = "site-a1b2c3d4"
        for parent in (case_root, hls_root):
            target = parent / casename
            target.mkdir(parents=True)
            (target / "owned.txt").write_text("owned", encoding="utf-8")

        moved = _move_site_directories_to_trash(case_root, hls_root, casename, uuid4())

        assert len(moved) == 2
        assert all(not item.original.exists() and item.trash.is_dir() for item in moved)
        assert all(item.trash.parent.name == ".Trash-ssas" for item in moved)

        _restore_site_directories_from_trash(moved)
        assert all(item.original.is_dir() and not item.trash.exists() for item in moved)


def test_site_directory_rejects_path_escape() -> None:
    with TemporaryDirectory() as directory:
        with pytest.raises(RuntimeError):
            _site_directory(Path(directory), "../another-site")


def test_permanent_delete_migration_has_child_first_cleanup_and_limited_execute_grant() -> None:
    source = (ROOT / "migrations/045_permanent_site_deletion.sql").read_text(encoding="utf-8")
    assert "DELETE FROM tracking.physical_track_sample WHERE run_id=ANY(run_ids)" in source
    assert source.index("DELETE FROM tracking.physical_track_sample") < source.index("DELETE FROM core.processing_run")
    assert "GRANT EXECUTE ON FUNCTION core.delete_site_owned_data(uuid) TO ssas_api" in source
    assert "deletion verification found dependent rows" in source

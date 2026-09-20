#!/usr/bin/env python3
"""Publish one computed safety result using runtime credentials from the environment."""

from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row


PUBLISHABLE_RUN_STATUSES = frozenset({"processing", "qa_required", "approved"})
PUBLISHER_MODULES = {
    "ttc": "publish_fhwa_ttc",
    "pet": "publish_fhwa_pet",
    "ppet": "publish_fhwa_ppet",
    "sgap": "publish_video_sgap",
    "tgap": "publish_video_tgap",
    "drac": "publish_fhwa_drac",
    "mdrac": "publish_fhwa_mdrac",
    "br": "publish_video_br",
}


def publish_result(connection: Any, metric: str, run_id: UUID, result_dir: Path) -> dict:
    try:
        module_name = PUBLISHER_MODULES[metric]
    except KeyError as exc:
        raise ValueError(f"不支援的安全指標 publisher: {metric}") from exc
    module = importlib.import_module(module_name)
    if metric == "ttc":
        return module.publish(connection, run_id, result_dir, dry_run=False)
    return module.publish(connection, run_id, result_dir)


def _credentials() -> tuple[str, str | None]:
    dsn = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if not dsn:
        raise RuntimeError("Missing required environment variable: SSAS_DATABASE_DSN")
    return dsn, os.environ.get("SSAS_LOCAL_POSTGRES_PASSWORD") or os.environ.get("PGPASSWORD")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metric", choices=tuple(PUBLISHER_MODULES), required=True)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--result-dir", type=Path, required=True)
    arguments = parser.parse_args()
    dsn, password = _credentials()
    kwargs: dict[str, Any] = {"row_factory": dict_row}
    if password:
        kwargs["password"] = password
    with psycopg.connect(dsn, **kwargs) as connection:
        result = publish_result(
            connection, arguments.metric, arguments.run_id, arguments.result_dir
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

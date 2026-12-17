"""Install only previously verified downloads for explicit, still-current runs."""

import argparse, json, shutil, os, tempfile
from pathlib import Path
from uuid import UUID
from psycopg.types.json import Jsonb
from api_test_runtime import running_api_environment
from ssas_api.sumo.common import RUN, artifacts, source_file, directory, signature, file_hash, encode
from ssas_api.sumo.worker import connect

FILES = {
    "sumo-export.zip": ("sumo_export_bundle", "application/zip"),
    "display-manifest.json": ("sumo_display_manifest", "application/json"),
}


def replace(src, dest):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        temp = Path(f.name)
    shutil.copy2(src, temp)
    assert file_hash(temp) == file_hash(src)
    os.replace(temp, dest)


def publish(sid, stage, backup):
    ready = json.loads((stage / (str(sid) + ".ready")).read_bytes())
    out = stage / str(sid)
    manifest = json.loads((out / "display-manifest.json").read_bytes())
    assert file_hash(out / "sumo-export.zip") == ready["checksum_sha256"] == manifest["bundle_sha256"]
    assert manifest["run_id"] == str(sid)
    with connect(running_api_environment()["SSAS_DATABASE_DSN"]) as db:
        previous = []
        try:
            with db.transaction():
                run = db.execute(
                    RUN
                    + " WHERE r.id=%s AND r.id=p.current_run_id AND p.status<>'archived' FOR SHARE OF p,r NOWAIT",
                    (sid,),
                ).fetchone()
                assert run and str(run["calibration_id"]) == manifest["calibration_id"]
                assert (
                    db.execute(
                        "select count(*) n from simulation.experiment where run_id=%s and status in ('running','queued','cancelling')",
                        (sid,),
                    ).fetchone()["n"]
                    == 0
                )
                assert signature(db, sid) == ready["sig"]
                root, base = directory(db, run)
                old = db.execute(
                    "select * from storage.artifact where run_id=%s and artifact_type=any(%s) and available for update nowait",
                    (sid, [v[0] for v in FILES.values()]),
                ).fetchall()
                bak = backup / str(sid)
                bak.mkdir(mode=0o700)
                (bak / "prior.json").write_bytes(encode(old))
                if ready["prior"]:
                    assert len(old) == 2
                    dest = base / "sumo"
                    for row in old:
                        f = source_file(db, run, row)
                        assert f.parent == dest and FILES[f.name][0] == row["artifact_type"]
                        assert file_hash(f) == row["checksum_sha256"]
                        if f.suffix == ".zip":
                            assert file_hash(f) == ready["prior"]
                    old_m = json.loads((dest / "display-manifest.json").read_bytes())
                    changes = []
                    for src in out.iterdir():
                        f = dest / src.name
                        assert f.resolve() == f and f.is_file()
                        if src.name not in FILES:
                            assert old_m["files"][src.name] == file_hash(f)
                            assert file_hash(src) == manifest["files"][src.name]
                        if file_hash(f) != file_hash(src):
                            assert src.name in {
                                *FILES,
                                "source-observations.json",
                                "routes.rou.xml",
                                "flows.rou.xml",
                            }
                            changes.append(src)
                    for src in changes:
                        f = dest / src.name
                        shutil.copy2(f, bak / f.name)
                        assert file_hash(f) == file_hash(bak / f.name)
                    for src in changes:
                        f = dest / src.name
                        replace(src, f)
                        previous.append((bak / f.name, f))
                    for row in old:
                        f = source_file(db, run, row)
                        db.execute(
                            "UPDATE storage.artifact SET checksum_sha256=%s,size_bytes=%s,updated_at=now() WHERE id=%s",
                            (file_hash(f), f.stat().st_size, row["id"]),
                        )
                else:
                    assert not old
                    dest = base / "sumo-demand"
                    assert not dest.exists()
                    with tempfile.TemporaryDirectory(dir=base) as tmp:
                        pending = Path(tmp) / dest.name
                        shutil.copytree(out, pending)
                        assert all(file_hash(f) == file_hash(pending / f.name) for f in out.iterdir())
                        pending.rename(dest)
                    previous.append((None, dest))
                    for name, (kind, mime) in FILES.items():
                        f = dest / name
                        rel = str(f.relative_to(root))
                        db.execute(
                            """INSERT INTO storage.artifact(site_id,project_id,run_id,calibration_id,stage,artifact_type,
                             storage_key,relative_path,checksum_sha256,size_bytes,mime_type,retention_class,metadata)
                            values(%s,%s,%s,%s,'sumo_display_export',%s,%s,%s,%s,%s,%s,'derived',%s)""",
                            (
                                run["site_id"],
                                run["project_id"],
                                sid,
                                run["calibration_id"],
                                kind,
                                rel,
                                rel,
                                file_hash(f),
                                f.stat().st_size,
                                mime,
                                Jsonb(
                                    {
                                        k: manifest[k]
                                        for k in (
                                            "variant",
                                            "paired_variant",
                                            "calibration_id",
                                            "fps",
                                            "frame_count",
                                            "width",
                                            "height",
                                            "grid_meters",
                                            "coordinate_source",
                                        )
                                    }
                                ),
                            ),
                        )
                a = artifacts(db, run)
                assert (
                    len(a) == 1
                    and a[0]["checksum_sha256"]
                    == file_hash(source_file(db, run, a[0]))
                    == ready["checksum_sha256"]
                )
                print(sid, manifest["vehicles"], [f.name for _, f in previous], flush=True)
        except Exception:
            for rollback, f in reversed(previous):
                if rollback is None:
                    f.rename(f.parent / (".unpublished-" + str(sid)))
                else:
                    replace(rollback, f)
            raise
        (bak / "published.json").write_bytes(encode(ready))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--stage", type=Path, required=True)
    p.add_argument("--backup", type=Path, required=True)
    p.add_argument("--runs", type=Path, required=True)
    p.add_argument("--apply", action="store_true", required=True)
    args = p.parse_args()
    for rid in json.loads(args.runs.read_text()):
        publish(UUID(rid), args.stage, args.backup)

"""Read-only verification of current SUMO demand downloads, including exports without HLS."""

import argparse
from hashlib import sha256
from io import BytesIO
from uuid import UUID
from zipfile import ZipFile
import json
from api_test_runtime import local_api_as_user
from api_client import ApiClient


def verify(api: ApiClient, rid: UUID):
    def get(url):
        res = api.request("GET", url)
        api.expect(res, 200)
        return res

    base = f"/api/runs/{rid}"
    items = get(base + "/artifacts").json()
    files = {}
    for kind in ("sumo_export_bundle", "sumo_display_manifest"):
        (item,) = [v for v in items if v["artifact_type"] == kind]
        r = get(item["content_url"])
        assert len(r.content) == item["size_bytes"]
        assert sha256(r.content).hexdigest() == item["checksum_sha256"] == r.headers["X-Checksum-SHA256"]
        files[kind] = r.content
    m = json.loads(files["sumo_display_manifest"])
    assert m["run_id"] == str(rid)
    assert sha256(files["sumo_export_bundle"]).hexdigest() == m.pop("bundle_sha256")
    with ZipFile(BytesIO(files["sumo_export_bundle"])) as z:
        assert json.loads(z.read("display-manifest.json")) == m
        for n in z.namelist():
            if n != "display-manifest.json":
                assert sha256(z.read(n)).hexdigest() == m["files"][n]
    caps = get(base + "/sumo-capabilities").json()
    (opt,) = caps["source_options"]
    assert opt["checksum_sha256"] == sha256(files["sumo_export_bundle"]).hexdigest()
    print(rid, m["vehicles"], m["observations"], caps["available"], caps["blockers"], flush=True)
    assert caps["available"] and opt["ready"] and opt["observed_vehicle_count"] == m["vehicles"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--user", required=True)
    p.add_argument("--run-id", type=UUID, nargs="+", required=True)
    args = p.parse_args()
    with local_api_as_user(args.user) as api:
        for rid in args.run_id:
            verify(api, rid)

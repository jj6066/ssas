"""Explicit HTTP intake test; mutations require --upload and are retained.

No passwords/Cookies: --user overrides identity only in the in-process app.
The running background worker performs validation/OCR. Polling observes work;
failed requests and failed jobs are never retried or restored.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

from api_client import ApiClient, ApiTestFailure
from api_test_runtime import local_api_as_user


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user",required=True)
    parser.add_argument("--sitename",required=True)
    parser.add_argument("--base-url")
    parser.add_argument("--deployment-url",help="Also verify live routes reject unauthenticated requests")
    parser.add_argument("--create-site",action="store_true")
    parser.add_argument("--timezone")
    parser.add_argument("--file",type=Path)
    parser.add_argument("--upload",action="store_true")
    parser.add_argument("--expected-status",choices=("invalid","input_required","time_confirmed"))
    parser.add_argument("--start-at")
    parser.add_argument("--end-at")
    parser.add_argument("--timeout-seconds",type=float,default=120)
    args=parser.parse_args()
    if bool(args.file) != args.upload:
        parser.error("--file and --upload must be provided together")
    if args.upload and not args.expected_status:
        parser.error("--expected-status is required for an upload")
    if args.create_site and (not args.upload or not args.timezone):
        parser.error("--create-site requires --upload and --timezone")
    if bool(args.start_at) != bool(args.end_at):
        parser.error("--start-at and --end-at must be supplied together")
    if args.deployment_url:
        live=ApiClient(args.deployment_url)
        try:
            unknown=str(uuid4())
            for path in (f"/api/sites/{unknown}/video-uploads",f"/api/video-uploads/{unknown}",
                         f"/api/videos/{unknown}/physical-time",
                         f"/api/videos/{unknown}/physical-time/frames/start?reference_id={unknown}"):
                live.expect(live.request("GET",path),401)
            live.expect(live.request("PUT",f"/api/videos/{unknown}/physical-time",payload={
                "reference_id":unknown,"actual_start_at":"2026-01-01T00:00:00Z",
                "actual_end_at":"2026-01-01T00:00:01Z"}),401)
            print(json.dumps({"live_auth_boundaries":"passed"}),flush=True)
        finally:
            live.close()
    with local_api_as_user(args.user,base_url=args.base_url) as api:
        def get(path):
            r=api.request("GET",path); api.expect(r,200); return api.json(r)
        def put(path,payload,expected=200,code=None):
            r=api.http.put(path,json=payload,headers={"Origin":api.base_url})
            api.expect(r,expected)
            data=r.json()
            if code and data.get("detail",{}).get("code") != code:
                raise ApiTestFailure(f"Expected error code {code}, received {data}")
            return data
        sites=[s for s in get("/api/sites") if s["name"]==args.sitename]
        if args.create_site:
            if sites:
                raise ApiTestFailure("Refusing to reuse an existing Site with --create-site")
            r=api.http.post("/api/sites",json={"name":args.sitename,"timezone":args.timezone},
                            headers={"Origin":api.base_url})
            api.expect(r,201)
            sites=[r.json()]
        if len(sites)!=1:
            raise ApiTestFailure("Expected one accessible Site with the exact name")
        site_id=sites[0]["id"]
        prefix=f"/api/sites/{site_id}"
        listing=get(prefix+"/video-uploads")
        checks=["list"]
        if not args.upload:
            for row in listing["items"]:
                get("/api/video-uploads/"+row["upload_id"])
                if row["video_id"]:
                    get("/api/videos/"+row["video_id"]+"/physical-time")
            print(json.dumps({"passed":True,"checks":checks,"total":listing["total"]}))
            return
        content=args.file.read_bytes()
        for headers, expected, code in (
            ({},422,"upload_size_required"),
            ({"X-Upload-Size":str(len(content)+1)},400,"upload_size_mismatch"),
            ({"X-Upload-Size":str(len(content)),"X-Upload-SHA256":"0"*64},400,"upload_checksum_mismatch"),
        ):
            rejected=api.http.put(prefix+"/project-video",params={"filename":args.file.name},
                                  content=content,headers={"Origin":api.base_url,
                                  "Content-Type":"application/octet-stream",**headers})
            api.expect(rejected,expected)
            if rejected.json().get("detail",{}).get("code")!=code:
                raise ApiTestFailure("Upload integrity gate returned the wrong code")
            checks.append(code)
        if get(prefix+"/video-uploads")["total"]!=listing["total"]:
            raise ApiTestFailure("Rejected upload created a durable receipt")
        r=api.http.put(prefix+"/project-video",params={"filename":args.file.name},
                      content=content,headers={"Origin":api.base_url,"Content-Type":"application/octet-stream",
                      "X-Upload-Size":str(len(content)),"X-Upload-SHA256":hashlib.sha256(content).hexdigest()})
        api.expect(r,202)
        receipt=r.json()
        if receipt["status"]!="validating" or receipt["project_id"] is not None:
            raise ApiTestFailure("Upload response prematurely created a Project")
        upload_id=receipt["upload_id"]
        print(json.dumps({"upload_id":upload_id,"site_id":site_id}),flush=True)
        deadline=time.monotonic()+args.timeout_seconds
        while True:
            receipt=get("/api/video-uploads/"+upload_id)
            if receipt["status"] not in ("validating","recognizing_time"):
                break
            if time.monotonic()>=deadline:
                raise ApiTestFailure("Timed out waiting for the worker; receipt retained")
            time.sleep(1)
        if receipt["status"]!=args.expected_status:
            raise ApiTestFailure(f"Unexpected terminal intake state: {receipt}")
        checks.append("worker_"+receipt["status"])
        resumed=get(prefix+"/video-uploads")
        if upload_id not in [row["upload_id"] for row in resumed["items"]]:
            raise ApiTestFailure("Receipt missing after reopening list")
        cards=get(prefix+"/project-videos")
        if receipt["status"]=="invalid":
            if receipt["project_id"] is not None or any(c["artifact_id"]==receipt["artifact_id"] for c in cards):
                raise ApiTestFailure("Invalid upload produced a Project/card")
        else:
            card=next((c for c in cards if c["video_id"]==receipt["video_id"]),None)
            if not card or "physical_time" not in card:
                raise ApiTestFailure("Validated video/card missing physical_time")
            result=get(prefix+"/project-results/"+receipt["artifact_id"])
            if result["physical_time"]["status"]!=receipt["physical_time"]["status"]:
                raise ApiTestFailure("Project result time state differs from intake")
            url="/api/videos/"+receipt["video_id"]+"/physical-time"
            detail=get(url)
            for key in ("start","end"):
                r=api.request("GET",detail["reference"][key]["image_url"])
                api.expect(r,200)
                if not r.headers.get("content-type","").startswith("image/jpeg") or not r.content:
                    raise ApiTestFailure("Reference image missing")
            checks.extend(["card","project_result","time_detail","reference_images"])
            if receipt["status"]=="input_required":
                r=api.http.post("/api/projects/"+receipt["project_id"]+"/analysis",
                                headers={"Origin":api.base_url})
                api.expect(r,409)
                if r.json().get("detail",{}).get("code")!="physical_time_required":
                    raise ApiTestFailure("Missing physical-time gate")
                checks.append("analysis_blocked")
                if args.start_at:
                    payload={"reference_id":detail["reference"]["reference_id"],
                             "actual_start_at":args.start_at,"actual_end_at":args.end_at}
                    put(url,payload|{"reference_id":str(uuid4())},409,"reference_changed")
                    put(url,payload|{"actual_end_at":args.start_at},422,"invalid_physical_time")
                    put(url,payload|{"actual_start_at":"not-a-date"},422,"invalid_physical_time")
                    first=put(url,payload)
                    second=put(url,payload)
                    if first["physical_time"]["time_basis_id"]!=second["physical_time"]["time_basis_id"]:
                        raise ApiTestFailure("Repeated manual input created another time basis")
                    if first["analysis"]!=second["analysis"]:
                        raise ApiTestFailure("Repeated manual input changed queued work")
                    checks.extend(["stale_reference","invalid_interval","invalid_datetime","manual_save","idempotent_save"])
        print(json.dumps({"passed":True,"upload_id":upload_id,"checks":checks},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()

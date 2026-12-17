"""Site map HTTP checks. Only --check-isolated writes fixtures, in a private PostgreSQL cluster."""
import argparse
from contextlib import contextmanager
import subprocess
import tempfile
import json
import math
from pathlib import Path
import re
from unittest.mock import patch
from uuid import UUID, uuid4
import xml.etree.ElementTree as ET

from api_client import ApiClient
from api_test_runtime import load_backend, local_api_as_user
from api_project_analysis_report import get_json


def validate(result, project, calibration, site):
    assert result["project_id"] == project
    assert result["project_name"] == calibration["project_name"]
    validate_svg(result, result["project_name"], calibration["geographic_control_points"], site)


def validate_svg(result, name, points, site):
    assert result["orientation"] == "north-up"
    assert all(isinstance(w, str) for w in result["warnings"])
    assert any("推估" in w for w in result["warnings"])
    svg = result["svg"]
    assert "<!DOCTYPE" not in svg and "<?" not in svg
    root = ET.fromstring(svg)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.find("{*}title").text == name
    assert root.get("data-orientation") == "north-up"
    assert float(root.get("data-radius-m")) >= 85
    lat, lon = float(root.get("data-latitude")), float(root.get("data-longitude"))
    assert (lat, lon) == (site["latitude"], site["longitude"])
    assert any(t.text == "N" and g.find("{*}path").get("d").startswith("M 0 40 V 0")
               for g in root.iterfind(".//{*}g") for t in g.findall("{*}text") if t.text == "N")
    assert "© OpenStreetMap contributors" not in svg
    assert "https://www.openstreetmap.org/copyright" in root.find("{*}desc").text
    # The viewport contains the road labels. Its only sibling is the compass.
    frame = root.find("{*}g")
    assert len(frame) == 2 and frame[0].get("clip-path") == "url(#viewport)"
    assert [el.text for el in frame[1].findall("{*}text")] == ["N"]
    meta = json.loads(root.find("{*}metadata").text)
    assert meta["warnings"] == result["warnings"]
    assert {v["id"] for v in meta["layers"]} >= {"road-surface", "sumo-lane-markings",
        "traffic-signals", "road-markings", "road-labels"}
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    assert len(set(ids)) == len(ids) and all(obj["id"] in ids for obj in meta["objects"])
    for el in root.iter():
        assert el.tag.split("}")[-1].lower() not in {"script","style","foreignobject","animate",
            "set","animatetransform","animatemotion","iframe","object","embed","image"}
        for key, value in el.attrib.items():
            key = key.split("}")[-1].lower()
            assert not key.startswith("on") and key != "base"
            if key == "href":
                assert value.startswith("#") or (el.tag.endswith("}a") and value.startswith("https://"))
            assert all(v.startswith("#") for v in re.findall(r"url\((.*?)\)", value, re.I))
    _, _, w, h = map(float, root.get("viewBox").split())
    outline = root.find(".//*[@id='observation-outline']")
    assert any(layer["id"] == "observation-area" for layer in meta["layers"]) == (points is not None)
    if points is None:
        assert outline is None and float(root.get("data-center-north-m")) == 0
        assert any("未繪製觀測區" in w for w in result["warnings"])
        return
    assert outline is not None
    xy = [tuple(map(float, pt.split(","))) for pt in outline.get("points").split()]
    assert len(set(xy)) == 4
    # Compare the two margins inside the map, excluding header and footer.
    ys = [y for x, y in xy]
    assert math.isclose(min(ys)-110, h-50-max(ys), abs_tol=0.001)
    center_north = float(root.get("data-center-north-m"))
    for (x, y), key in zip(xy, ("lte", "rte", "rbe", "lbe")):
        point = points[key]
        assert 30 < x < w-30 and 110 < y < h-50
        # Independently check east-right, north-up and map scale near the site.
        scale = (w-60)/(2*float(root.get("data-radius-m")))
        east = math.radians(point["longitude"]-lon)*6378137*math.cos(math.radians(lat))
        north = math.radians(point["latitude"]-lat)*6378137
        assert math.isclose((x-w/2)/scale, east, abs_tol=1)
        assert math.isclose((h/2+30-y)/scale + center_north, north, abs_tol=1)


def exercise_errors(api: ApiClient, path, row, backend):
    from ssas_api import geographic_map as gm
    overrides = backend.app.dependency_overrides
    identity = overrides.pop(backend.current_user)
    try:
        api.expect(api.request("GET", path), 401)
    finally:
        overrides[backend.current_user] = identity
    with backend.pool.connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT u.id FROM iam.app_user u WHERE u.status='active'
                       AND NOT EXISTS (SELECT 1 FROM iam.workspace_member m
                       JOIN core.site s ON s.workspace_id=m.workspace_id
                       JOIN core.project p ON p.site_id=s.id WHERE m.user_id=u.id AND p.id=%s)
                       LIMIT 1""", (path.split("/")[3],))
        other = cur.fetchone()
    assert other, "No active nonmember account for the negative permission check"
    try:
        overrides[backend.current_user] = lambda: other
        api.expect(api.request("GET", path), 404)
    finally:
        overrides[backend.current_user] = identity
    for changes, text in [({"latitude": None}, "經緯度"), ({"calibration_status": None}, "校正"),
                          ({"lte_longitude": None}, "地理點"),
                          ({"lte_longitude": row["rte_longitude"], "lte_latitude": row["rte_latitude"]}, "四角")]:
        with patch.object(gm, "project_location", return_value={**row, **changes}):
            r = api.request("GET", path)
            api.expect(r, 422)
            assert text in r.json()["detail"]
    # Mirror a fixture outside local coverage, never writing the original points.
    reflected = {k: -v if k.endswith("longitude") else v for k,v in row.items()}
    with patch.object(gm, "project_location", return_value=reflected):
        r = api.request("GET", path)
        api.expect(r, 422)
        assert "路網" in r.json()["detail"]
    title = '專案 <路口> & "北向".mp4'
    with patch.object(gm, "project_location", return_value={**row, "project_name": title}):
        r = api.request("GET", path)
        api.expect(r, 200)
        assert ET.fromstring(r.json()["svg"]).find("{*}title").text == title



def check_site(api, site, args):
    path = f"/api/sites/{site['id']}/geographic-map"
    r = api.request("GET", path)
    api.expect(r, 200)
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"] == "private, no-store"
    result = r.json()
    assert set(result) == {"site_id", "site_name", "calibration_id", "orientation", "warnings", "svg"}
    assert result["site_id"] == site["id"] and result["site_name"] == site["name"]
    active = site["calibration_status"] == "active"
    assert result["calibration_id"] == (site["calibration_id"] if active else None)
    points = {key: {axis: site[key+"_"+axis] for axis in ("latitude","longitude")}
              for key in ("lte","rte","rbe","lbe")} if active else None
    validate_svg(result, site["name"], points, site)
    if args.output:
        (args.output / (site["id"]+".svg")).write_text(result["svg"])
    if args.deployment_url:
        live = ApiClient(args.deployment_url)
        try:
            live.expect(live.request("GET", path), 401)
        finally:
            live.close()
    print("PASS site", site["id"], "HTTP 200", len(r.content), "bytes")
    return path


def check_site_errors(api, site, path):
    from ssas_api import geographic_map as gm
    backend = load_backend()
    overrides = backend.app.dependency_overrides
    identity = overrides.pop(backend.current_user)
    try:
        api.expect(api.request("GET", path), 401)
        with backend.pool.connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT u.id FROM iam.app_user u WHERE u.status='active'
                AND NOT EXISTS (SELECT 1 FROM iam.workspace_member m JOIN core.site s
                  ON s.workspace_id=m.workspace_id WHERE m.user_id=u.id AND s.id=%s) LIMIT 1""",
                        (site["id"],))
            other = cur.fetchone()
        assert other
        overrides[backend.current_user] = lambda: other
        api.expect(api.request("GET", path), 404)
    finally:
        overrides[backend.current_user] = identity
    for bad in (path.replace(site["id"], "invalid"), path+"?project_id="+site["id"]):
        r = api.request("GET", bad)
        api.expect(r, 422)
        assert isinstance(r.json()["detail"], str)
    api.expect(api.request("GET", path, payload={"title": "不可指定"}), 422)
    for error, status in ((FileNotFoundError(), 503), (subprocess.TimeoutExpired("render", 0), 504)):
        with patch.object(gm.subprocess, "run", side_effect=error):
            r = api.request("GET", path)
            api.expect(r, status)
            assert isinstance(r.json()["detail"], str)
    print("PASS site permissions, invalid input, unavailable renderer and timeout")


@contextmanager
def temporary_postgres():
    """Private Unix socket only. Never issue fixture SQL on the application database."""
    import psycopg
    from psycopg.rows import dict_row
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="ssas-site-map-") as temp:
        cluster = Path(temp) / "data"
        subprocess.run([bindir/"initdb", "-D", cluster, "-A", "trust", "--no-locale",
                        "-E", "UTF8"], check=True, stdout=subprocess.DEVNULL)
        ctl = [bindir/"pg_ctl", "-D", cluster, "-w"]
        subprocess.run(ctl+["-l", Path(temp)/"server.log", "-o", f"-h '' -k {temp}", "start"], check=True)
        try:
            with psycopg.connect(host=temp, dbname="postgres", autocommit=True, row_factory=dict_row) as db:
                assert Path(db.execute("SHOW data_directory").fetchone()["data_directory"]) == cluster
                yield db
        finally:
            subprocess.run(ctl+["stop"], check=True)


def check_isolated(api, site, args):
    from ssas_api import geographic_map as gm
    backend = load_backend()
    user_id = backend.app.dependency_overrides[backend.current_user]()["id"]
    sid, wid, cam, first, second = (uuid4() for _ in range(5))
    path = f"/api/sites/{sid}/geographic-map"
    title = '地點 <松山> & "校正"'
    lon, lat = site["longitude"], site["latitude"]
    assert site["calibration_status"] == "active", "Select a calibrated site for the fixture"
    axes = [key+"_"+axis for key in ("lte","rte","rbe","lbe") for axis in ("longitude","latitude")]
    values = [site[k] for k in axes]
    original = gm.site_location

    with temporary_postgres() as db:
        db.execute("""
            CREATE EXTENSION postgis;
            CREATE SCHEMA core;
            CREATE SCHEMA iam;
            CREATE TABLE iam.workspace_member(workspace_id uuid,user_id uuid);
            CREATE TABLE core.site(id uuid, workspace_id uuid,name text,location geometry,status text);
            CREATE TABLE core.camera(id uuid,site_id uuid,status text,active_calibration_id uuid);
            CREATE TABLE core.project(id uuid,site_id uuid,status text);
            CREATE TABLE core.calibration_version(id uuid,camera_id uuid,version int,status text,
                lte_longitude float,lte_latitude float,rte_longitude float,rte_latitude float,
                rbe_longitude float,rbe_latitude float,lbe_longitude float,lbe_latitude float)
        """)
        db.execute("INSERT INTO iam.workspace_member VALUES (%s,%s)", (wid,user_id))
        db.execute("INSERT INTO core.site VALUES (%s,%s,%s,ST_SetSRID(ST_Point(%s,%s),4326),'active')",
                   (sid,wid,title,lon,lat))
        db.execute("INSERT INTO core.camera VALUES (%s,%s,'active',null)", (cam,sid))

        def fixture_location(cursor, user, key):
            with db.cursor() as cur:
                return original(cur, user, key)

        def get(status=200, word=""):
            r = api.request("GET", path)
            api.expect(r, status)
            obj = r.json()
            if status != 200:
                assert word in obj["detail"]
            else:
                assert obj["site_name"] == title and obj["site_id"] == str(sid)
            return obj

        def add_calibration(key, camera, version, points):
            db.execute("INSERT INTO core.calibration_version VALUES (%s,%s,%s,'active',%s,%s,%s,%s,%s,%s,%s,%s)",
                       (key,camera,version,*points))

        with patch.object(gm, "site_location", fixture_location):
            empty = get()
            assert empty["calibration_id"] is None
            validate_svg(empty, title, None, site)
            if args.output:
                (args.output / "no-calibration.svg").write_text(empty["svg"])
            add_calibration(second, uuid4(), 1, values)
            db.execute("UPDATE core.camera SET active_calibration_id=%s", (second,))
            assert get() == empty  # A different camera's calibration must never leak.
            db.execute("DELETE FROM core.calibration_version")
            add_calibration(first, cam, 1, values)
            db.execute("UPDATE core.camera SET active_calibration_id=%s", (first,))
            before = get()
            assert before["calibration_id"] == str(first)
            for _ in range(2):
                db.execute("INSERT INTO core.project VALUES (%s,%s,'active')", (uuid4(), sid))
                assert get() == before
            db.execute("UPDATE core.project SET status='archived'")
            assert get() == before
            changed = [(v + (lon if i % 2 == 0 else lat))/2 for i,v in enumerate(values)]
            add_calibration(second, cam, 2, changed)
            assert get() == before
            db.execute("UPDATE core.camera SET active_calibration_id=%s", (second,))
            after = get()
            assert after["calibration_id"] == str(second)
            def outline(obj):
                return ET.fromstring(obj["svg"]).find(".//*[@id='observation-outline']").get("points")
            assert outline(before) != outline(after)
            db.execute("UPDATE core.calibration_version SET lte_longitude=rte_longitude,lte_latitude=rte_latitude")
            get(422, "校正")
            db.execute("UPDATE core.calibration_version SET status='draft'")
            assert get() == empty
            db.execute("UPDATE core.site SET location=ST_Point(%s,%s)", (-lon,lat))
            get(422, "路網")
            db.execute("UPDATE core.site SET location=NULL")
            get(422, "經緯度")
            db.execute("UPDATE core.site SET name=' '")
            get(422, "名稱")
            db.execute("UPDATE core.site SET status='archived'")
            get(404, "地點")
    print("PASS isolated PostgreSQL: 0/1/2/archived projects, calibration change, missing data and errors")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True)
    parser.add_argument("--sitename", required=True)
    parser.add_argument("--site-id", type=UUID)
    parser.add_argument("--check-isolated", action="store_true", help="Run private PostgreSQL fixture checks")
    parser.add_argument("--check-projects", action="store_true", help="Also check the legacy project endpoint")
    parser.add_argument("--project-id", type=UUID)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check-errors", action="store_true")
    parser.add_argument("--deployment-url", help="Check live anonymous denial over HTTP")
    args = parser.parse_args()
    with local_api_as_user(args.user) as api:
        candidates = ([get_json(api, f"/api/sites/{args.site_id}")] if args.site_id else get_json(api, "/api/sites"))
        sites = [s for s in candidates if s["name"] == args.sitename and s["status"] != "archived"]
        assert len(sites) == 1
        site = sites[0]
        path = check_site(api, site, args)
        if args.check_errors:
            check_site_errors(api, site, path)
        if args.check_isolated:
            check_isolated(api, site, args)
        if not (args.check_projects or args.project_id):
            return
        videos = get_json(api, f"/api/sites/{site['id']}/project-videos")
        projects = {v["project_id"] for v in videos if v["project_id"]}
        if args.project_id:
            projects &= {str(args.project_id)}
        if args.project_id:
            assert projects
        for project in sorted(projects):
            path = f"/api/projects/{project}/geographic-map"
            calibration = get_json(api, f"/api/projects/{project}/calibration")
            response = api.request("GET", path)
            api.expect(response, 200)
            assert response.headers["content-type"].startswith("application/json")
            validate(response.json(), project, calibration, site)
            if args.output:
                (args.output / (project+".svg")).write_text(response.json()["svg"])
            if args.check_errors:
                from ssas_api.geographic_map import project_location
                backend = load_backend()
                with backend.pool.connection() as conn, conn.cursor() as cur:
                    row = project_location(cur, backend.app.dependency_overrides[backend.current_user]()["id"], project)
                exercise_errors(api, path, row, backend)
            if args.deployment_url:
                live = ApiClient(args.deployment_url)
                try:
                    live.expect(live.request("GET", path), 401)
                finally:
                    live.close()
            print("PASS", project, "HTTP 200", len(response.content), "bytes", "errors" if args.check_errors else "")


if __name__ == "__main__":
    main()

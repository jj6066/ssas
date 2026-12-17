"""Read only the SSAS export subset. Never execute a supplied configuration."""

import json
import math
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .common import Failure, digest, encode, file_hash, observed_query, require

MODES = ("routes", "flows")
XML = {
    "net": {"net", "location", "edge", "lane", "junction", "connection", "request"},
    "routes": {"routes", "vType", "route", "vehicle", "flow"},
    "fcd-export": {"fcd-export", "timestep", "vehicle"},
}


def xml(data, root):
    try:
        text = data.decode("utf-8")
        require(
            "<!" not in re.sub(r"<!--.*?-->", "", text, flags=re.S) and "\x00" not in text,
            "xml_invalid",
            "禁止 XML 實體或外部參照",
        )
        tree = ET.fromstring(text)
    except (UnicodeError, ET.ParseError):
        raise Failure("xml_invalid", "XML 格式錯誤") from None
    require(tree.tag == root, "xml_invalid", "XML 根元素錯誤")
    for node in tree.iter():
        require(node.tag in XML[root], "xml_invalid", "不支援的 XML 元素")
        node.attrib.pop("{http://www.w3.org/2001/XMLSchema-instance}noNamespaceSchemaLocation", None)
        require(
            not any(
                re.search("file|href|url|schema|include|path|output|input|actionStep", k, re.I)
                for k in node.attrib
            ),
            "xml_invalid",
            "禁止 XML 外部檔案參照",
        )
    return tree


def number(v):
    value = float(v)
    require(math.isfinite(value))
    return value


def geometry(net, manifest, net_hash):
    x0, y0 = map(number, net.find("location").get("netOffset").split(","))
    grid = number(manifest["grid_meters"])
    w, h = [(manifest[k] - 1) * grid for k in ("width", "height")]
    require(min(w, h, grid) > 0)
    lanes, edges = {}, []
    for edge in net.findall("edge"):
        entry = dict(id=edge.get("id"), from_node=edge.get("from"), to_node=edge.get("to"), lanes=[])
        for lane in edge.findall("lane"):
            line = []
            for pair in lane.get("shape").split():
                x, y = map(number, pair.split(","))
                line.append([x - x0, h - y + y0])
            item = dict(
                id=lane.get("id"),
                index=int(lane.get("index")),
                width_m=number(lane.get("width")),
                speed_limit_mps=number(lane.get("speed")),
                centerline_m=line,
                polygon_m=None,
            )
            require(len(line) >= 2 and item["id"] not in lanes)
            lanes[item["id"]] = item
            entry["lanes"].append(item)
        edges.append(entry)
    require(lanes)
    return dict(
        offset=[x0, y0],
        width=w,
        height=h,
        lanes=lanes,
        network=dict(source_sha256=net_hash, geometry_status="estimated", edges=edges),
        region=dict(source="run_calibration_control_points", polygon_m=[[0, 0], [w, 0], [w, h], [0, h]]),
    )


def demand(tree, mode, grouped, initial, geo):
    types = {
        v.get("id"): dict(
            type_id=v.get("id"),
            length_m=number(v.get("length")),
            width_m=number(v.get("width")) if v.get("width") else None,
            dimension_source="class_prior",
        )
        for v in tree.findall("vType")
    }
    routes = {r.get("id"): r.get("edges") for r in tree.findall("route")}
    flow = mode == "flows"
    require(not tree.findall("vehicle" if flow else "flow"))
    result = {}
    for v in tree.findall("flow" if flow else "vehicle"):
        vid = v.get("id")
        if flow:
            require(vid.startswith("flow_") and v.get("number") == "1")
            vid = vid.removeprefix("flow_")
        require(
            vid in grouped and vid not in result, "identity_mapping_invalid", "需求車號不唯一或來源不符"
        )
        first = grouped[vid][0]
        speed, t = initial[vid]
        depart = number(v.get("begin" if flow else "depart"))
        lane = routes[v.get("route")] + "_" + v.get("departLane")
        require(lane in geo["lanes"] and depart == first["physical_time_seconds"])
        require(
            v.get("departSpeed") is not None and number(v.get("departSpeed")) == speed,
            "source_export_needs_refresh",
            "估計初速不符，請重新匯出 SUMO",
        )
        kind = types[v.get("type")]
        require(kind["length_m"] > 0)
        result[vid] = dict(
            type_id=kind["type_id"],
            requested_depart_s=depart,
            initial_speed_mps=speed,
            initial_speed_source_time_s=t,
            initial_speed_estimation_offset_s=t - depart,
            lane=lane,
            position=number(v.get("departPos")),
        )
    require(result.keys() == grouped.keys(), "identity_mapping_invalid", "需求缺少車輛")
    return types, result


def verify_fcd(tree, rows, geo, types, vehicles):
    remaining = {(r["physical_time_seconds"], str(r["flag"])): r for r in rows}
    require(len(remaining) == len(rows))
    ox, oy = geo["offset"]
    for step in tree:
        t = number(step.get("time"))
        for v in step:
            vid = v.get("id")
            r = remaining.pop((t, vid), None)
            require(r is not None and v.get("type") == vehicles[vid]["type_id"])
            angle = r["safety_heading_rad"]
            half = types[v.get("type")]["length_m"] / 2
            expected = dict(
                x=r["center_x_m"] + half * math.cos(angle) + ox,
                y=geo["height"] - (r["center_y_m"] + half * math.sin(angle)) + oy,
                angle=(90 + math.degrees(angle)) % 360,
                speed=r["speed_mps"],
                acceleration=r["acceleration_mps2"],
            )
            for k, val in expected.items():
                require(
                    v.get(k) is None if val is None else number(v.get(k)) == val,
                    "source_mismatch",
                    "實測 FCD 與資料庫不一致",
                )
    require(not remaining, "source_mismatch", "實測 FCD 缺少觀測")


def validate(conn, path, run, artifact, config, staging=None, mode=None):
    require(path.stat().st_size <= config["max_input_bytes"], "input_limit", "輸入超出設定容量")
    require(
        file_hash(path) == artifact["checksum_sha256"] and path.stat().st_size == artifact["size_bytes"],
        "checksum_mismatch",
        "匯出包雜湊不符",
    )
    with ZipFile(path) as z:
        require(
            sum(i.file_size for i in z.infolist()) <= config["max_input_bytes"],
            "input_limit",
            "輸入超出設定容量",
        )
        require(
            len(set(z.namelist())) == len(z.namelist())
            and all("/" not in n and "\\" not in n and n not in (".", "..") for n in z.namelist())
        )
        m = json.loads(z.read("display-manifest.json"))
        for name in z.namelist():
            if name != "display-manifest.json":
                require(
                    digest(z.read(name)) == m["files"][name], "checksum_mismatch", "來源檔案雜湊不符"
                )
        cal = run["calibration"]
        require(
            cal
            and all(m[k] == str(run[k]) for k in ("run_id", "project_id", "calibration_id"))
            and (m["width"], m["height"], m["grid_meters"])
            == (cal["aerial_grid_width"], cal["aerial_grid_height"], cal["grid_meters"]),
            "source_mismatch",
            "分析或校正快照不符",
        )
        evidence = json.loads(z.read("network-source-manifest.json"))
        require(
            all(evidence["context"][k] == m[k] for k in ("project_id", "calibration_id"))
            and evidence["context"]["current_run_id"] == m["run_id"]
            and all(evidence["files"][k] == m["files"][k] for k in ("net.xml", "geometry-evidence.json"))
        )
        geometry_cal = json.loads(z.read("geometry-evidence.json"))["calibration"]
        require(
            all(geometry_cal[key] == m[key] for key in ("width", "height", "grid_meters")),
            "source_mismatch",
            "路網校正尺寸不符",
        )
        # The exporter maps the four image control points to the calibrated canvas corners.
        corners = cal["image_control_points"]
        matrix = geometry_cal["homography"]
        for key, x, y in [
            ("lt", 0, 0),
            ("rt", m["width"] - 1, 0),
            ("rb", m["width"] - 1, m["height"] - 1),
            ("lb", 0, m["height"] - 1),
        ]:
            point = corners[key]
            u, v, w = (a * point["x"] + b * point["y"] + c for a, b, c in matrix)
            require(
                w and round(u / w) == x and round(v / w) == y, "source_mismatch", "觀測區與校正四角不符"
            )
        rows = conn.execute(observed_query(), (run["run_id"],)).fetchall()
        require(
            rows and rows == json.loads(z.read("source-observations.json")),
            "source_mismatch",
            "觀測快照與資料庫不符",
        )
        grouped, initial = {}, {}
        for row in rows:
            require(
                all(
                    row[k] is not None and math.isfinite(row[k])
                    for k in ("center_x_m", "center_y_m", "safety_heading_rad")
                ),
                "source_invalid",
                "觀測缺少有效車體位置或方向",
            )
            t = row["physical_time_seconds"]
            require(
                t is not None and math.isfinite(t) and t >= 0,
                "physical_time_missing",
                "缺少有效物理時間",
            )
            vid = str(row["flag"])
            grouped.setdefault(vid, []).append(row)
            speed = row["speed_mps"]
            if speed is not None and math.isfinite(speed) and speed >= 0:
                initial.setdefault(vid, (speed, t))
        missing = sorted(grouped.keys() - initial.keys(), key=int)
        if missing:
            raise Failure("initial_speed_unavailable", "車輛缺少有效初速", missing)
        require(len(grouped) == m["vehicles"] and len(rows) == m["observations"])
        net = xml(z.read("net.xml"), "net")
        geo = geometry(net, m, m["files"]["net.xml"])
        demands = {key: xml(z.read(key + ".rou.xml"), "routes") for key in MODES}
        routes, flows = [demand(demands[k], k, grouped, initial, geo) for k in MODES]
        require(routes == flows, "source_mismatch", "兩種需求設定不一致")
        types, vehicles = routes
        require(
            any("estimated initial speed" in note for note in m["limitations"]),
            "source_export_needs_refresh",
            "請重新匯出含估計初速標記的 SUMO 包",
        )
        verify_fcd(xml(z.read("observed.fcd.xml"), "fcd-export"), rows, geo, types, vehicles)
        if staging:
            # Strip generator comments (including private paths) and schema hints.
            ET.ElementTree(net).write(staging / "net.xml", encoding="utf-8")
            ET.ElementTree(demands[mode]).write(staging / "demand.xml", encoding="utf-8")
            (staging / "observations.json").write_bytes(encode(rows))
        return grouped, types, vehicles, geo

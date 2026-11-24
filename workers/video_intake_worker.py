"""Durable video validation/OCR, run by the existing analysis worker.

No case ROI, clock date, source path or selected-frame default. OCR reads entire
frames at the two ends only; no intermediate clock or constant-rate test.
"""
from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime
import csv
import io
import math
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from ssas_api.analysis_jobs import create_project_upload, parse_ffprobe
from ssas_api.video_intake import continue_analysis, publish_basis


class InvalidVideo(ValueError):
    pass


class UnreliableClock(ValueError):
    pass


def command(args, *, text=True):
    result = subprocess.run(args, capture_output=True, text=text)
    if result.returncode:
        raise InvalidVideo("影片無法完整解析或解碼")  # Do not expose filesystem paths.
    return result.stdout


def validate_video(path, work):
    probe = json.loads(command(["ffprobe","-v","error","-select_streams","v:0",
                                "-show_streams","-show_format","-of","json",str(path)]))
    try:
        metadata = parse_ffprobe(probe)
    except (ValueError, TypeError) as exc:
        raise InvalidVideo("影片資訊無效") from exc
    # Strict sequential decode, independent of container's estimated frame count.
    progress = command(["ffmpeg","-nostdin","-v","error","-xerror","-err_detect","explode",
                        "-i",str(path),"-map","0:v:0","-an","-vsync","0",
                        "-progress","pipe:1","-f","null","-"])
    counts = re.findall(r"^frame=(\d+)$", progress, re.M)
    if not counts or int(counts[-1]) < 2:
        raise InvalidVideo("影片不足兩個可解碼影格")
    count = int(counts[-1])
    window = endpoint_window(count, metadata.fps)
    selected = sorted(set(range(window)) | set(range(count-window,count)))
    expression = "+".join(f"eq(n,{i})" for i in selected)
    command(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(path),"-map","0:v:0",
             "-vf",f"select='{expression}'","-vsync","0",str(work/"%d.png")])
    images = [(number,work/f"{index}.png") for index,number in enumerate(selected,start=1)]
    if any(not image.is_file() for _,image in images):
        raise InvalidVideo("無法擷取驗證影格")
    # Preserve the measured frame count; container dates never confirm physical time.
    return replace(metadata,frame_count=count), images


CLOCK = re.compile(r"(?<!\d)(\d{4})[-/.](\d{2})[-/.](\d{2})\s+(\d{2}):(\d{2}):(\d{2})(?!\d)")


def parse_clock(text, timezone_name):
    matches = list(CLOCK.finditer(text))
    if len(matches) != 1:
        raise UnreliableClock("影格沒有唯一完整日期時間")
    naive = datetime(*(int(x) for x in matches[0].groups()))
    zone = ZoneInfo(timezone_name)
    value = naive.replace(tzinfo=zone)
    # Refuse ambiguous or nonexistent local times instead of guessing a DST fold.
    from datetime import timezone
    if value.utcoffset() != naive.replace(tzinfo=zone,fold=1).utcoffset():
        raise UnreliableClock("影片時鐘的時區時間不唯一")
    if value.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive:
        raise UnreliableClock("影片時鐘不符合地點時區")
    return value


def endpoint_window(frame_count, fps):
    # The displayed clock has one-second resolution. Search at most one media
    # second at either end, never crossing into the other half of a short clip.
    return min(max(1, math.ceil(fps)), frame_count // 2)


def clock_anchors(observations, frame_count):
    """Use the two observed times as the approximate full-video interval.

    Only endpoint observations are accepted. Source frames remain in evidence;
    boundary anchors preserve the existing downstream interpolation contract.
    """
    if len(observations) != 2 or frame_count < 2:
        raise UnreliableClock("缺少起訖時間證據")
    (first,start),(last,end) = observations
    if not 0 <= first < last < frame_count or end <= start:
        raise UnreliableClock("起訖物理時間沒有遞增")
    return [(0,start),(frame_count-1,end)]


def ocr_command(executable, image, mode, *formats):
    process = subprocess.run([executable,str(image),"stdout","--psm",str(mode),*formats],
                             capture_output=True,text=True)
    if process.returncode:
        raise RuntimeError("ocr_execution_failed")
    return process.stdout


def read_clock_bands(source, bands, timezone_name, executable):
    import cv2
    candidates = set()
    with tempfile.TemporaryDirectory(prefix="clock-line-") as temp:
        target = Path(temp)/"text.png"
        for top, bottom, left, right in sorted(bands):
            gray = cv2.cvtColor(source[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
            prepared = cv2.resize(255-gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            if not cv2.imwrite(str(target), prepared):
                raise RuntimeError("ocr_image_write_failed")
            for mode in (6, 7):
                try:
                    candidates.add(parse_clock(ocr_command(executable, target, mode), timezone_name))
                except ValueError:
                    continue
    if len(candidates) > 1:
        raise UnreliableClock("影格日期時間辨識結果不一致")
    return candidates.pop() if candidates else None


def read_clock(image, timezone_name, executable):
    """Locate date text independently of sparse-page OCR, then recognize its line.

    Region coordinates come from image OCR boxes, not a site's fixed rectangle.
    The block layout can locate overlays missed entirely by sparse modes 11/12.
    """
    import cv2
    source = cv2.imread(str(image))
    if source is None:
        raise RuntimeError("ocr_image_unavailable")
    # Locate dark overlay panels from image data before asking OCR to find text.
    # A timestamp line is wide relative to character/panel height. The dimensions
    # and position remain image-derived, including overlays away from top-left.
    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    split, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    dark_split, _ = cv2.threshold(gray[gray <= split], 0, 255,
                                  cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    panels = set()
    # Exact darkest pixels and data-derived dark cluster accommodate compression.
    for threshold in {int(gray.min()), dark_split}:
        _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rectangles = [cv2.boundingRect(c) for c in contours if len(c) >= 4]
        wide = [(x, y, w, h) for x, y, w, h in rectangles
                if w >= h * len("YYYY-MM-DD HH:MM:SS") / 2]
        if wide:
            left, top, width, height = max(wide, key=lambda r: r[2]*r[3])
            panels.add((top, top+height, left, left+width))
    value = read_clock_bands(source, panels, timezone_name, executable)
    if value is not None:
        return value
    boxes = list(csv.DictReader(
        io.StringIO(ocr_command(executable, image, 6, "tsv")), delimiter="\t"))
    bands = set()
    for box in boxes:
        if not re.search(r"\d{4}[-/.]", box.get("text", "")):
            continue
        # Use the detected line, including separated date/time tokens.
        line = [b for b in boxes if b.get("level") == "5" and b.get("text", "").strip()
                and all(b.get(k) == box.get(k) for k in
                        ("page_num", "block_num", "par_num", "line_num"))]
        if not line:
            continue
        left = min(int(b["left"]) for b in line)
        top = min(int(b["top"]) for b in line)
        right = max(int(b["left"])+int(b["width"]) for b in line)
        bottom = max(int(b["top"])+int(b["height"]) for b in line)
        padding = (bottom-top)//2
        bands.add((max(0, top-padding), min(source.shape[0], bottom+padding),
                   max(0, left-padding), min(source.shape[1], right+padding)))
    value = read_clock_bands(source, bands, timezone_name, executable)
    if value is not None:
        return value
    return read_clock_legacy(image, timezone_name, executable)


def read_clock_legacy(image, timezone_name, executable):
    """Find date-text bands from OCR boxes, never from a case-specific ROI."""
    import cv2
    readings = []
    for mode in (11,12):
        try:
            readings.append(parse_clock(ocr_command(executable,image,mode),timezone_name))
        except ValueError:
            readings.append(None)
    if readings[0] is not None and readings[0] == readings[1]:
        return readings[0]
    source = cv2.imread(str(image))
    if source is None:
        raise RuntimeError("ocr_image_unavailable")
    boxes = csv.DictReader(io.StringIO(ocr_command(executable,image,11,"tsv")),delimiter="\t")
    bands = set()
    for box in boxes:
        if re.search(r"\d{4}[-/.]",box.get("text", "")):
            left,top,width,height = (int(box[k]) for k in ("left","top","width","height"))
            padding = height // 2
            # Estimate a complete timestamp's width from detected character size.
            right = left + math.ceil(width * len("YYYY-MM-DD HH:MM:SS") / len(box["text"]))
            bands.add((max(0,top-padding),min(source.shape[0],top+height+padding),
                       max(0,left-padding),min(source.shape[1],right+padding)))
    with tempfile.TemporaryDirectory(prefix="clock-text-") as temp:
        target = Path(temp)/"text.png"
        # Prefer continuous strokes. Binary contrast is a fallback only when
        # continuous images yield no complete date, since it can lose loops.
        for binary_mode in (False,True):
            candidates = set()
            for top,bottom,left,right in sorted(bands):
                band = source[top:bottom,left:right]
                channels = cv2.split(band)
                variants = [cv2.cvtColor(band,cv2.COLOR_BGR2GRAY)]
                for index in range(len(channels)):
                    others = [channel for i,channel in enumerate(channels) if i != index]
                    variants.append(cv2.subtract(cv2.min(*others),channels[index]))
                for variant in variants:
                    if binary_mode:
                        _,contrast = cv2.threshold(variant,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
                    else:
                        contrast = cv2.normalize(variant,None,0,255,cv2.NORM_MINMAX)
                    scale = 2 if binary_mode else 3
                    enlarged = cv2.resize(255-contrast,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
                    if not cv2.imwrite(str(target),enlarged):
                        raise RuntimeError("ocr_image_write_failed")
                    values = []
                    for mode in (6,7):
                        try:
                            values.append(parse_clock(ocr_command(executable,target,mode),timezone_name))
                        except ValueError:
                            values.append(None)
                    if values[0] is not None and values[0] == values[1]:
                        candidates.add(values[0])
            if len(candidates) == 1:
                return candidates.pop()
            if candidates:
                raise UnreliableClock("影格日期時間辨識結果不一致")
    raise UnreliableClock("影格沒有唯一完整日期時間")


def recognize(images, timezone_name, frame_count, *, window_frames):
    executable = os.environ.get("SSAS_TESSERACT") or shutil.which("tesseract")
    if not executable:
        raise RuntimeError("ocr_engine_unavailable")
    ordered = sorted(images)
    starts = [(f,p) for f,p in ordered if f < window_frames]
    ends = [(f,p) for f,p in reversed(ordered) if f >= frame_count-window_frames]
    observations = []
    for candidates in (starts,ends):
        for frame,image in candidates:
            try:
                timestamp = read_clock(image,timezone_name,executable)
            except UnreliableClock:
                continue
            observations.append((frame,timestamp))
            break
        else:
            raise UnreliableClock("影片開頭或結尾無法辨識完整日期時間")
    anchors = clock_anchors(observations,frame_count)
    return anchors, {"method":"tesseract_endpoint_interval","ocr_pipeline":"image_panel_detected_line_invert_scale_sparse_fallback",
        "timezone":timezone_name,
        "observations":[{"frame_number":f,"timestamp":t.isoformat()} for f,t in observations],
        "clock_resolution_seconds":1,"endpoint_window_frames":window_frames,
        "mapping_assumption":"linear_between_endpoint_times",
        "boundary_times_approximate":any(f != boundary for (f,_),boundary in
                                         zip(observations,(0,frame_count-1)))}


def process_intake(conn, intake):
    """Connection holds a session advisory lock throughout slow external work."""
    with conn.cursor() as cur:
        cur.execute("""SELECT a.*,s.timezone FROM storage.artifact a
                       JOIN core.site s ON s.id=a.site_id WHERE a.id=%s AND a.available""",
                    (intake["artifact_id"],))
        artifact = cur.fetchone()
        cur.execute("SELECT config_value #>> '{}' AS value FROM public._systeminfo WHERE config_key='root_path'")
        root = Path(cur.fetchone()["value"]).resolve()
    conn.commit()
    if not artifact:
        raise RuntimeError("source_unavailable")
    path = (root/artifact["relative_path"]).resolve()
    if root not in path.parents:
        raise RuntimeError("invalid_source_path")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source,"sha256").hexdigest()
    if path.stat().st_size != artifact["size_bytes"] or digest != artifact["checksum_sha256"]:
        raise InvalidVideo("已儲存的影片與接收紀錄不一致")
    with tempfile.TemporaryDirectory(prefix="intake-",dir=path.parent) as temp:
        work = Path(temp)
        metadata,images = validate_video(path,work)
        reference_dir = path.parent/str(intake["reference_id"])
        reference_dir.mkdir(exist_ok=True)
        frame_info = {}
        for name,(frame,image) in (("start",images[0]),("end",images[-1])):
            dest = reference_dir/f"{name}.jpg"
            command(["ffmpeg","-nostdin","-v","error","-y","-i",str(image),str(dest)])
            frame_info[name] = {"frame_number":frame,"relative_path":str(dest.relative_to(root))}
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT * FROM core.video_intake WHERE id=%s FOR UPDATE",(intake["id"],))
            intake = cur.fetchone()
            if intake["status"] not in {"validating","recognizing_time"}:
                return
            if not intake["video_asset_id"]:
                project = create_project_upload(cur,site_id=intake["site_id"],video_artifact_id=artifact["id"],
                    original_filename=artifact["metadata"]["original_filename"],
                    checksum_sha256=digest,size_bytes=artifact["size_bytes"],mime_type=artifact["mime_type"],
                    video=metadata,created_by=intake["created_by"],allow_pending_calibration=True)
                intake["video_asset_id"] = project.video_asset_id
                cur.execute("UPDATE storage.artifact SET project_id=%s WHERE id=%s",(project.project_id,artifact["id"]))
                thumbnail = reference_dir/"start.jpg"
                data = thumbnail.read_bytes()
                cur.execute("""INSERT INTO storage.artifact(
                    site_id,project_id,artifact_type,stage,storage_backend,relative_path,
                    checksum_sha256,size_bytes,mime_type,access_level,retention_class,metadata,created_by)
                    VALUES (%s,%s,'video_thumbnail','project_upload','local',%s,%s,%s,
                            'image/jpeg','workspace','derived',%s,%s)""",
                    (intake["site_id"],project.project_id,str(thumbnail.relative_to(root)),
                     hashlib.sha256(data).hexdigest(),len(data),
                     Jsonb({"source_artifact_id":str(artifact["id"]),"frame_number":0}),intake["created_by"]))
            intake["metadata"].update({"decoded_frame_count":metadata.frame_count,"frames":frame_info})
            if intake.get("auto_recognize_time") is False:
                intake["metadata"]["time_reason"] = {
                    "code":"manual_time_requested","message":"上傳時選擇人工輸入日期時間"}
                cur.execute("""UPDATE core.video_intake SET status='input_required',video_asset_id=%s,
                    metadata=%s,error=NULL,updated_at=now() WHERE id=%s""",
                    (intake["video_asset_id"],Jsonb(intake["metadata"]),intake["id"]))
                return
            cur.execute("""UPDATE core.video_intake SET status='recognizing_time',video_asset_id=%s,
                           metadata=%s,error=NULL,updated_at=now() WHERE id=%s""",
                        (intake["video_asset_id"],Jsonb(intake["metadata"]),intake["id"]))
        try:
            anchors,evidence = recognize(images,artifact["timezone"],metadata.frame_count,
                                         window_frames=endpoint_window(metadata.frame_count,metadata.fps))
        except (UnreliableClock,ValueError) as exc:
            with conn.transaction():
                only_ocr = intake.get("time_acquisition_mode") == "ocr_only"
                state = "time_recognition_failed" if only_ocr else "input_required"
                intake["metadata"]["time_reason"] = {
                    "code":"ocr_time_not_recognized" if only_ocr else "clock_not_reliable","message":str(exc)}
                conn.execute("""UPDATE core.video_intake SET status=%s,metadata=%s,
                                error=NULL,updated_at=now() WHERE id=%s""",
                             (state,Jsonb(intake["metadata"]),intake["id"]))
            return
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT * FROM core.video_intake WHERE id=%s FOR UPDATE",(intake["id"],))
            intake = cur.fetchone()
            publish_basis(cur,intake,anchors[0][1],anchors[-1][1],intake["created_by"],
                          anchors=anchors,evidence=evidence)


def process_one(conn, intake_id=None, *, confirmation_only=False):
    """Crash recovery uses PostgreSQL session lock release, not an expiring lease."""
    rows = conn.execute("""
        SELECT * FROM core.video_intake
        WHERE ((NOT %s AND status IN ('validating','recognizing_time'))
           OR (status='time_confirmed' AND analysis_job_id IS NULL))
          AND (%s::uuid IS NULL OR id=%s::uuid)
        ORDER BY created_at,id
        """,(confirmation_only,intake_id,intake_id)).fetchall()
    conn.commit()
    for row in rows:
        locked = conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked",
                              ("video-intake:"+str(row["id"]),)).fetchone()["locked"]
        conn.commit()
        if not locked:
            continue
        try:
            row = conn.execute("SELECT * FROM core.video_intake WHERE id=%s",(row["id"],)).fetchone()
            conn.commit()
            if row["status"] == "time_confirmed":
                with conn.transaction(),conn.cursor() as cur:
                    cur.execute("SELECT * FROM core.video_intake WHERE id=%s FOR UPDATE",(row["id"],))
                    continue_analysis(cur,cur.fetchone())
                continue
            if row["status"] not in {"validating","recognizing_time"}:
                continue
            try:
                process_intake(conn,row)
            except Exception as exc:
                conn.rollback()
                invalid = isinstance(exc,InvalidVideo) and row["video_asset_id"] is None
                state = "invalid" if invalid else "failed"
                error = {"code":"video_decode_failed" if invalid else "intake_processing_failed",
                         "message":str(exc) if invalid else "影片處理作業失敗，請聯絡管理者"}
                with conn.transaction():
                    conn.execute("UPDATE core.video_intake SET status=%s,error=%s,updated_at=now() WHERE id=%s",
                                 (state,Jsonb(error),row["id"]))
                print(f"video intake {row['id']} failed: {type(exc).__name__}",flush=True)
            return True
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))",
                         ("video-intake:"+str(row["id"]),))
            conn.commit()
    return False

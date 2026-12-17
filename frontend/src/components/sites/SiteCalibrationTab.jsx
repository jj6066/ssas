import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Image as ImageIcon,
  Loader2,
  MapPinned,
  Maximize2,
  Minimize2,
  MoveHorizontal,
  RotateCcw,
  Scan,
  Send,
  Video,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { rememberAnalysisJob } from "@/lib/analysisJobTracking";
import { mayFollowCalibration } from "@/lib/calibrationFollowup";
import { calibrationImageUrl } from "@/lib/calibrationImageUrl";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import PngExportButton from "@/components/ui/PngExportButton";
import { cn } from "@/lib/utils";
import { exportImageUrlAsPng } from "@/lib/pngExport";
import GoogleMapPicker from "./GoogleMapPicker";

const POINT_META = {
  lt: { image: "lt", earth: "lte", position: "遠端左側", color: "#2563eb" },
  rt: { image: "rt", earth: "rte", position: "遠端右側", color: "#7c3aed" },
  lb: { image: "lb", earth: "lbe", position: "近端左側", color: "#ea580c" },
  rb: { image: "rb", earth: "rbe", position: "近端右側", color: "#dc2626" },
};

const POINT_ORDER = ["lt", "rt", "lb", "rb"];

function createEmptyPoints() {
  return {
    lt: { x: null, y: null, lat: null, lng: null },
    rt: { x: null, y: null, lat: null, lng: null },
    lb: { x: null, y: null, lat: null, lng: null },
    rb: { x: null, y: null, lat: null, lng: null },
  };
}

function createPointsFromCalibration(calibration) {
  const points = createEmptyPoints();
  for (const key of POINT_ORDER) {
    const earthKey = POINT_META[key].earth;
    const imagePoint = calibration.image_control_points?.[key] || {};
    const geographicPoint = calibration.geographic_control_points?.[earthKey] || {};
    const values = {
      x: imagePoint.x,
      y: imagePoint.y,
      lat: geographicPoint.latitude,
      lng: geographicPoint.longitude,
    };
    points[key] = Object.fromEntries(
      Object.entries(values).map(([name, value]) => [name, Number.isFinite(value) ? value : null])
    );
  }
  return points;
}

function calibrationOutputStatus(calibration) {
  if (["queued", "processing"].includes(calibration.latest_job?.status)) return "processing";
  if (["failed", "cancelled"].includes(calibration.latest_job?.status)) return "error";
  if (calibration.aerialmap_artifact?.id) return "completed";
  return "idle";
}

const ACTIVE_ANALYSIS_STATUSES = new Set(["queued", "running"]);
const ANALYSIS_POLL_MILLISECONDS = 3000;

export default function SiteCalibrationTab({ site, initialCalibration, projectVideo, autoRequestAnalysis = true, readOnly = false, onCalibrationChange = undefined }) {
  const [calibration, setCalibration] = useState(initialCalibration);
  const hasSiteLocation = typeof site.latitude === "number" && typeof site.longitude === "number";
  const latitude = hasSiteLocation ? site.latitude : 22.6372;
  const longitude = hasSiteLocation ? site.longitude : 120.3023;
  const videoArtifactId = calibration.source_video_artifact_id;
  const videoUrl = videoArtifactId ? `/api/artifacts/${videoArtifactId}/content` : "";
  const [points, setPoints] = useState(() => createPointsFromCalibration(initialCalibration));
  const [selected, setSelected] = useState("lt");
  const [frameSize, setFrameSize] = useState({ width: 0, height: 0 });
  const [frameReady, setFrameReady] = useState(false);
  const [frameError, setFrameError] = useState("");
  const serverThumbnailUrl = projectVideo?.thumbnail_artifact_id ? `/api/artifacts/${projectVideo.thumbnail_artifact_id}/content` : "";
  const [outputStatus, setOutputStatus] = useState(() => calibrationOutputStatus(initialCalibration));
  const [outputArtifactId, setOutputArtifactId] = useState(initialCalibration.aerialmap_artifact?.id || "");
  const aerialImageUrl = calibrationImageUrl(
    { ...calibration.aerialmap_artifact, id: outputArtifactId }, calibration.etag,
  );
  const [outputError, setOutputError] = useState(initialCalibration.latest_job?.error_summary || "");
  const [staleConflict, setStaleConflict] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [analysisFollowup, setAnalysisFollowup] = useState({ jobId: "", status: "", error: "" });
  const [aerialZoom, setAerialZoom] = useState(1);
  const [aerialFitMode, setAerialFitMode] = useState("full");
  const [aerialPan, setAerialPan] = useState({ x: 0, y: 0 });
  const [aerialImageSize, setAerialImageSize] = useState({ width: 0, height: 0 });
  const [aerialViewportSize, setAerialViewportSize] = useState({ width: 0, height: 0 });
  const [aerialDragging, setAerialDragging] = useState(false);
  const [aerialFullscreen, setAerialFullscreen] = useState(false);
  const [draggingPoint, setDraggingPoint] = useState(null);
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const aerialViewportRef = useRef(null);
  const aerialDragRef = useRef(null);
  const requestedAnalysisRef = useRef(new Set());
  const submittedCalibrationJobRef = useRef(null);
  const analysisIsActive = Boolean(calibration.pending_run_id) || ACTIVE_ANALYSIS_STATUSES.has(analysisFollowup.status);
  const interactionLocked = readOnly || outputStatus === "processing" || analysisIsActive;

  useEffect(() => {
    setAerialZoom(1);
    setAerialFitMode("full");
    setAerialPan({ x: 0, y: 0 });
  }, [aerialImageUrl]);

  const applyCalibration = useCallback((nextCalibration, { replacePoints = false } = {}) => {
    setCalibration(nextCalibration);
    onCalibrationChange?.(nextCalibration);
    setOutputArtifactId(nextCalibration.aerialmap_artifact?.id || "");
    setOutputStatus(calibrationOutputStatus(nextCalibration));
    setOutputError(nextCalibration.latest_job?.error_summary || "");
    if (replacePoints) {
      setPoints(createPointsFromCalibration(nextCalibration));
      setStaleConflict(false);
    }
  }, [onCalibrationChange]);

  const reloadCalibration = useCallback(async ({ replacePoints = false } = {}) => {
    if (!calibration.project_id) return null;
    const current = await api.request(`/api/projects/${calibration.project_id}/calibration`);
    applyCalibration(current, { replacePoints });
    return current;
  }, [applyCalibration, calibration.project_id]);

  const requestProjectAnalysis = useCallback(async (currentCalibration) => {
    if (
      !autoRequestAnalysis
      || Boolean(projectVideo?.physical_time && projectVideo.physical_time.reason?.code !== "video_validation_required")
      || !mayFollowCalibration(currentCalibration, submittedCalibrationJobRef.current)
      || !currentCalibration.project_id
      || currentCalibration.pending_run_id
      || (currentCalibration.current_run_id && !currentCalibration.analysis_stale)
    ) return;
    const requestKey = `${currentCalibration.project_id}:${currentCalibration.etag}`;
    if (requestedAnalysisRef.current.has(requestKey)) return;
    requestedAnalysisRef.current.add(requestKey);
    setAnalysisFollowup({ jobId: "", status: "queued", error: "" });
    try {
      const job = await api.request(`/api/projects/${currentCalibration.project_id}/analysis`, {
        method: "POST",
      });
      rememberAnalysisJob(currentCalibration.project_id, job.analysis_job_id);
      setAnalysisFollowup({ jobId: job.analysis_job_id, status: job.status, error: "" });
      await reloadCalibration().catch(() => null);
    } catch (error) {
      setAnalysisFollowup({ jobId: "", status: "failed", error: error.message || "無法建立完整分析工作" });
      if (error.status === 409) await reloadCalibration().catch(() => null);
    }
  }, [autoRequestAnalysis, reloadCalibration, projectVideo]);

  useEffect(() => {
    if (!calibration.project_id) return undefined;
    let active = true;
    let timer;
    const poll = async () => {
      try {
        const current = await api.request(`/api/projects/${calibration.project_id}/calibration`);
        if (!active) return;
        applyCalibration(current, {
          replacePoints: current.latest_job?.status === "completed",
        });
        if (current.latest_job?.status === "completed") {
          await requestProjectAnalysis(current);
        }
        const calibrationJobActive = ["queued", "processing"].includes(current.latest_job?.status);
        const nextPollMilliseconds = current.pending_run_id
          ? ANALYSIS_POLL_MILLISECONDS
          : calibrationJobActive
            ? 2000
            : 30000;
        timer = window.setTimeout(poll, nextPollMilliseconds);
      } catch (error) {
        if (!active) return;
        setOutputStatus("error");
        setOutputError(error.message || "無法取得 Calibration 工作狀態");
      }
    };
    timer = window.setTimeout(poll, outputStatus === "processing" || calibration.pending_run_id ? 1200 : 30000);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [applyCalibration, calibration.pending_run_id, calibration.project_id, outputStatus, requestProjectAnalysis]);

  useEffect(() => {
    if (outputStatus === "completed") requestProjectAnalysis(calibration);
  }, [calibration, outputStatus, requestProjectAnalysis]);

  useEffect(() => {
    const jobId = analysisFollowup.jobId;
    if (!jobId) return undefined;
    let active = true;
    let timer;
    const poll = async () => {
      try {
        const job = await api.request(`/api/analysis-jobs/${jobId}`);
        if (!active) return;
        setAnalysisFollowup({ jobId, status: job.status, error: job.error_summary || "" });
        if (ACTIVE_ANALYSIS_STATUSES.has(job.status)) {
          timer = window.setTimeout(poll, ANALYSIS_POLL_MILLISECONDS);
        } else {
          await reloadCalibration().catch(() => null);
        }
      } catch {
        if (active) timer = window.setTimeout(poll, ANALYSIS_POLL_MILLISECONDS);
      }
    };
    poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [analysisFollowup.jobId, reloadCalibration]);

  useEffect(() => {
    const viewport = aerialViewportRef.current;
    if (!viewport) return undefined;
    const updateSize = () => setAerialViewportSize({ width: viewport.clientWidth, height: viewport.clientHeight });
    const observer = new ResizeObserver(updateSize);
    observer.observe(viewport);
    updateSize();
    const handleFullscreenChange = () => setAerialFullscreen(document.fullscreenElement === viewport);
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => {
      observer.disconnect();
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
    };
  }, []);

  const completedPairs = POINT_ORDER.filter((key) => {
    const point = points[key];
    return [point.x, point.y, point.lat, point.lng].every((value) => typeof value === "number" && Number.isFinite(value));
  }).length;
  const complete = completedPairs === POINT_ORDER.length;

  const updatePoint = (key, changes) => {
    if (interactionLocked) return;
    setPoints((current) => ({
      ...current,
      [key]: { ...current[key], ...changes },
    }));
    if (!interactionLocked) setOutputStatus(outputArtifactId ? "completed" : "idle");
    setOutputError("");
  };

  const drawFrameZero = () => {
    const videoElement = videoRef.current;
    const canvas = canvasRef.current;
    if (!videoElement || !canvas || !videoElement.videoWidth || !videoElement.videoHeight) return;
    const context = canvas.getContext("2d");
    canvas.width = videoElement.videoWidth;
    canvas.height = videoElement.videoHeight;
    context.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
    setFrameSize({ width: canvas.width, height: canvas.height });
    setFrameReady(true);
  };

  const seekFrameZero = () => {
    const videoElement = videoRef.current;
    if (!videoElement) return;
    const target = Number.isFinite(videoElement.duration) && videoElement.duration > 0 ? Math.min(0.04, videoElement.duration / 2) : 0.01;
    try { videoElement.currentTime = target; } catch { drawFrameZero(); }
  };

  const handleVideoLoaded = () => {
    const videoElement = videoRef.current;
    if (!videoElement) return;
    seekFrameZero();
    if (videoElement.readyState >= 2) drawFrameZero();
  };

  const updateFramePoint = (event, key) => {
    if (!frameReady || interactionLocked) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const x = Math.max(0, Math.min(frameSize.width, Math.round(((event.clientX - rect.left) / rect.width) * frameSize.width)));
    const y = Math.max(0, Math.min(frameSize.height, Math.round(((event.clientY - rect.top) / rect.height) * frameSize.height)));
    updatePoint(key, { x, y });
  };

  const handleFrameClick = (event) => updateFramePoint(event, selected);
  const handleFramePointerMove = (event) => {
    if (draggingPoint) updateFramePoint(event, draggingPoint);
  };

  const resetSelected = () => {
    updatePoint(selected, { x: null, y: null, lat: null, lng: null });
  };

  const requestConversion = async () => {
    if (interactionLocked) return;
    if (!videoArtifactId) {
      setOutputStatus("error");
      setOutputError("Project 找不到來源影片，無法執行 Calibration");
      return;
    }
    if (!complete) return;
    setOutputStatus("processing");
    setOutputError("");
    setStaleConflict(false);
    setAnalysisFollowup({ jobId: "", status: "", error: "" });
    try {
      const payload = {
        ...Object.fromEntries(POINT_ORDER.map((key) => [key, { x: points[key].x, y: points[key].y }])),
        ...Object.fromEntries(POINT_ORDER.map((key) => {
          const earthKey = POINT_META[key].earth;
          return [earthKey, { latitude: points[key].lat, longitude: points[key].lng }];
        })),
      };
      const submitted = await api.request(`/api/projects/${calibration.project_id}/calibration`, {
        method: "PUT",
        headers: { "If-Match": `"${calibration.etag}"` },
        body: JSON.stringify(payload),
      });
      submittedCalibrationJobRef.current = submitted.job_id;
      await reloadCalibration().catch(() => null);
    } catch (error) {
      if (error.status === 412) {
        setOutputStatus(outputArtifactId ? "completed" : "idle");
        setStaleConflict(true);
        setOutputError("Calibration 已被其他使用者更新；目前編輯內容尚未送出。");
        return;
      }
      if (error.status === 409 && String(error.message || "").includes("Calibration 正在轉換中")) {
        setOutputStatus(outputArtifactId ? "completed" : "idle");
        setStaleConflict(true);
        setOutputError("另一位使用者已送出 Calibration 轉換；目前編輯內容尚未送出。");
        return;
      }
      setOutputStatus("error");
      setOutputError(error.message || "無法建立 Calibration 工作");
    }
  };

  const acceptLatestCalibration = async () => {
    setReloading(true);
    try {
      await reloadCalibration({ replacePoints: true });
    } catch (error) {
      setOutputError(error.message || "無法重新載入 Calibration");
    } finally {
      setReloading(false);
    }
  };

  const mapCenter = useMemo(() => ({ lat: latitude, lng: longitude }), [latitude, longitude]);
  const siteLocation = useMemo(() => hasSiteLocation ? ({ lat: site.latitude, lng: site.longitude }) : null, [hasSiteLocation, site.latitude, site.longitude]);
  const aerialFitScale = useMemo(() => {
    if (!aerialImageSize.width || !aerialImageSize.height || !aerialViewportSize.width || !aerialViewportSize.height) return 1;
    const availableWidth = Math.max(1, aerialViewportSize.width - 32);
    const availableHeight = Math.max(1, aerialViewportSize.height - 32);
    const widthScale = availableWidth / aerialImageSize.width;
    const fullScale = Math.min(widthScale, availableHeight / aerialImageSize.height);
    return aerialFitMode === "full" ? fullScale : widthScale;
  }, [aerialFitMode, aerialImageSize, aerialViewportSize]);
  const aerialScale = aerialFitScale * aerialZoom;

  const adjustAerialZoom = (factor) => {
    setAerialZoom((current) => Math.max(0.05, current * factor));
  };

  const setAerialFit = (mode) => {
    setAerialFitMode(mode);
    setAerialZoom(1);
    setAerialPan({ x: 0, y: 0 });
  };

  const handleAerialPointerDown = (event) => {
    if (!outputArtifactId || event.button !== 0 || event.target.closest("button")) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    aerialDragRef.current = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, pan: aerialPan };
    setAerialDragging(true);
  };

  const handleAerialPointerMove = (event) => {
    const drag = aerialDragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    setAerialPan({
      x: drag.pan.x + event.clientX - drag.x,
      y: drag.pan.y + event.clientY - drag.y,
    });
  };

  const endAerialDrag = (event) => {
    if (aerialDragRef.current?.pointerId === event.pointerId) {
      aerialDragRef.current = null;
      setAerialDragging(false);
    }
  };

  const toggleAerialFullscreen = async () => {
    const viewport = aerialViewportRef.current;
    if (!viewport) return;
    if (document.fullscreenElement === viewport) await document.exitFullscreen();
    else await viewport.requestFullscreen();
  };

  return (
    <div className="space-y-4">
      {staleConflict && <div className="flex flex-col justify-between gap-3 rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-sm sm:flex-row sm:items-center">
        <div><p className="font-semibold text-amber-900">此地點相機已有較新的 Calibration 工作或資料</p><p className="mt-1 text-xs leading-5 text-amber-800">為避免舊頁面覆蓋他人的變更，本次送出已被拒絕。重新載入後會以最新 v1 取代目前未送出的編輯內容。</p></div>
        <Button type="button" size="sm" variant="outline" disabled={reloading} onClick={acceptLatestCalibration} className="shrink-0 border-amber-500/40 bg-background">
          <RotateCcw className={cn("h-3.5 w-3.5", reloading && "animate-spin")} /> {reloading ? "載入中" : "載入最新版本"}
        </Button>
      </div>}

      {calibration.pending_run_id && <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-3 text-xs text-sky-900">
        <span className="font-semibold">鳥瞰圖已更新，完整分析正在背景執行。</span> 此頁每分鐘更新一次；完成前仍保留上一套可用結果，且不可重複送出。
      </div>}

      {!calibration.pending_run_id && ACTIVE_ANALYSIS_STATUSES.has(analysisFollowup.status) && <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-3 text-xs text-sky-900">
        <span className="font-semibold">完整分析工作已排入佇列。</span> 此頁每分鐘更新一次，完成前不可重複送出。
      </div>}

      {calibration.analysis_stale && !calibration.pending_run_id && <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-900">
        <span className="font-semibold">目前分析需要重算。</span> Calibration v1 已更新，但最新分析沒有成功發布；上一套可用結果仍然保留。
      </div>}

      {["failed", "cancelled"].includes(analysisFollowup.status) && <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-900">
        <span className="font-semibold">Calibration 已成功，但完整分析未完成。</span> {analysisFollowup.error || (calibration.current_run_id ? "上一套可用分析結果仍然保留。" : "請檢查分析工作後重試。")}
      </div>}

      <div className="pb-1">
        <div className="grid w-full min-w-0 grid-cols-1 gap-3 xl:grid-cols-[minmax(0,1.12fr)_minmax(0,1.12fr)_minmax(300px,0.76fr)]">
          <WorkspacePane
            number="01"
            title="影片"
            icon={Video}
          >
            <div
              className="relative h-[clamp(300px,41vh,500px)] touch-none cursor-crosshair overflow-hidden bg-slate-900"
              onClick={handleFrameClick}
              onPointerMove={handleFramePointerMove}
              onPointerUp={() => setDraggingPoint(null)}
              onPointerLeave={() => setDraggingPoint(null)}
              role="button"
              tabIndex={0}
              aria-label="在影片第零幀設定影像座標"
            >
              {serverThumbnailUrl ? (
                <img src={serverThumbnailUrl} alt="影片第 0 幀" className="h-full w-full object-fill" onLoad={(event) => { setFrameSize({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight }); setFrameReady(true); setFrameError(""); }} onError={() => setFrameError("後臺縮圖載入失敗，請重新整理後再試。")}/>
              ) : videoUrl ? (
                <canvas ref={canvasRef} className="h-full w-full object-fill" />
              ) : (
                <div className="flex h-full flex-col items-center justify-center px-6 text-center"><Video className="h-8 w-8 text-slate-500" /><p className="mt-3 text-sm font-semibold text-white">尚未載入參考影片</p><p className="mt-1 text-xs text-slate-400">上傳影片後，系統會擷取第 0 幀供人工標定。</p></div>
              )}
              {videoUrl && !frameReady && !frameError && (
                <div className="absolute inset-0 flex items-center justify-center bg-slate-950/70 text-sm text-white">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 擷取第 0 幀
                </div>
              )}
              {frameError && !serverThumbnailUrl && <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-950/85 px-6 text-center text-white"><AlertTriangle className="h-7 w-7 text-amber-400" /><p className="mt-3 text-sm font-semibold">原始影片無法由瀏覽器解碼</p><p className="mt-1 text-xs leading-5 text-slate-300">{frameError}</p></div>}
              {POINT_ORDER.map((key) => {
                const point = points[key];
                if (!frameReady || !frameSize.width || !frameSize.height || typeof point.x !== "number" || typeof point.y !== "number") return null;
                const meta = POINT_META[key];
                return (
                  <button
                    key={key}
                    type="button"
                    disabled={interactionLocked}
                    onPointerDown={(event) => {
                      if (interactionLocked) return;
                      event.stopPropagation();
                      setSelected(key);
                      setDraggingPoint(key);
                    }}
                    onClick={(event) => event.stopPropagation()}
                    className={cn(
                      "absolute flex h-8 w-8 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-[3px] border-white text-[10px] font-bold text-white shadow-lg transition-transform hover:scale-110",
                      selected === key && "ring-4 ring-white/40",
                      interactionLocked && "cursor-not-allowed opacity-70"
                    )}
                    style={{
                      left: `${(point.x / frameSize.width) * 100}%`,
                      top: `${(point.y / frameSize.height) * 100}%`,
                      backgroundColor: meta.color,
                    }}
                  >
                    {meta.image.toUpperCase()}
                  </button>
                );
              })}
              <div className="absolute bottom-2 left-2 rounded-md bg-slate-950/75 px-2.5 py-1.5 text-[10px] text-white backdrop-blur">
                選取 {POINT_META[selected].image.toUpperCase()} 後，在影像點擊定位
              </div>
            </div>
            {videoUrl && !serverThumbnailUrl && (
              <video
                ref={videoRef}
                src={videoUrl}
                muted
                playsInline
                preload="auto"
                className="fixed -left-[9999px] top-0 h-px w-px opacity-0 pointer-events-none"
                onLoadedMetadata={seekFrameZero}
                onLoadedData={handleVideoLoaded}
                onCanPlay={drawFrameZero}
                onSeeked={drawFrameZero}
                onError={() => setFrameError("瀏覽器無法解碼此影片；請改用 H.264 編碼的 MP4 或可播放的 WebM。")}
              />
            )}
          </WorkspacePane>

          <WorkspacePane
            number="02"
            title="衛星地圖"
            icon={MapPinned}
          >
            <div className={cn("h-[clamp(300px,41vh,500px)]", interactionLocked && "pointer-events-none opacity-80")}>
              <GoogleMapPicker
                center={mapCenter}
                siteLocation={siteLocation}
                siteName={site.name}
                points={points}
                selected={selected}
                onSelect={setSelected}
                onChange={(key, coordinates) => updatePoint(key, coordinates)}
              />
            </div>
          </WorkspacePane>

          <WorkspacePane
            number="03"
            title="鳥瞰圖"
            icon={ImageIcon}
          >
            <div
              ref={aerialViewportRef}
              className={cn(
                "relative touch-none select-none overflow-hidden bg-slate-900",
                aerialFullscreen ? "h-screen w-screen" : "h-[clamp(300px,41vh,500px)]",
                outputArtifactId && (aerialDragging ? "cursor-grabbing" : "cursor-grab")
              )}
              style={{
                backgroundImage: "radial-gradient(circle, rgba(148,163,184,0.2) 1px, transparent 1px)",
                backgroundSize: "18px 18px",
              }}
              onWheel={(event) => {
                if (!outputArtifactId) return;
                event.preventDefault();
                adjustAerialZoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
              }}
              onPointerDown={handleAerialPointerDown}
              onPointerMove={handleAerialPointerMove}
              onPointerUp={endAerialDrag}
              onPointerCancel={endAerialDrag}
              onDoubleClick={(event) => {
                if (!event.target.closest("button") && outputArtifactId) toggleAerialFullscreen();
              }}
              role="region"
              aria-label="鳥瞰圖檢視器"
            >
              {outputArtifactId && (
                <>
                  <div className="pointer-events-none absolute left-3 top-3 z-10 rounded-md border border-white/10 bg-slate-950/70 px-2.5 py-1.5 text-[10px] text-slate-200 shadow backdrop-blur">
                    拖曳查看 · 滾輪縮放 · 雙擊全螢幕
                  </div>
                  <div
                    className="absolute bottom-4 right-4 z-20 flex items-center gap-1 rounded-xl border border-white/15 bg-slate-950/85 p-1.5 text-white shadow-xl backdrop-blur"
                    onDoubleClick={(event) => event.stopPropagation()}
                  >
                    <ViewerButton label="符合寬度" active={aerialFitMode === "width" && aerialZoom === 1} onClick={() => setAerialFit("width")}>
                      <MoveHorizontal className="h-4 w-4" />
                    </ViewerButton>
                    <ViewerButton label="完整顯示" active={aerialFitMode === "full" && aerialZoom === 1} onClick={() => setAerialFit("full")}>
                      <Scan className="h-4 w-4" />
                    </ViewerButton>
                    <span className="mx-0.5 h-5 w-px bg-white/15" />
                    <ViewerButton label="縮小" onClick={() => adjustAerialZoom(1 / 1.2)}>
                      <ZoomOut className="h-4 w-4" />
                    </ViewerButton>
                    <button
                      type="button"
                      className="min-w-14 rounded-md px-2 py-1.5 text-[11px] font-semibold tabular-nums transition-colors hover:bg-white/15"
                      onClick={() => setAerialFit(aerialFitMode)}
                      aria-label="重設鳥瞰圖縮放"
                      title="重設目前顯示模式"
                    >
                      {Math.round(aerialZoom * 100)}%
                    </button>
                    <ViewerButton label="放大" onClick={() => adjustAerialZoom(1.2)}>
                      <ZoomIn className="h-4 w-4" />
                    </ViewerButton>
                    <span className="mx-0.5 h-5 w-px bg-white/15" />
                    <ViewerButton label={aerialFullscreen ? "離開全螢幕" : "全螢幕"} onClick={toggleAerialFullscreen}>
                      {aerialFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
                    </ViewerButton>
                    <PngExportButton
                      dark
                      className="h-auto w-auto border-transparent bg-transparent p-1.5"
                      filename={`${calibration.project_name || site.casename || "project"}-calibration-v1-aerialmap`}
                      label="匯出影像 PNG"
                      onExport={() => exportImageUrlAsPng(aerialImageUrl, `${calibration.project_name || site.casename || "project"}-calibration-v1-aerialmap`)}
                    />
                  </div>
                </>
              )}

              {outputArtifactId ? (
                <div
                  className={cn("absolute left-1/2 top-1/2 will-change-transform", !aerialDragging && "transition-transform duration-150")}
                  style={{
                    width: aerialImageSize.width || 1,
                    height: aerialImageSize.height || 1,
                    transform: `translate3d(calc(-50% + ${aerialPan.x}px), calc(-50% + ${aerialPan.y}px), 0) scale(${aerialScale})`,
                  }}
                >
                  <img
                    src={aerialImageUrl}
                    alt="鳥瞰圖"
                    className="h-full w-full rounded-sm border border-white/20 object-fill shadow-2xl"
                    draggable={false}
                    onLoad={(event) => setAerialImageSize({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight })}
                    onError={() => {
                      setOutputStatus("error");
                      setOutputError("鳥瞰圖檔案載入失敗");
                    }}
                  />
                </div>
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center px-5 text-center">
                  <ImageIcon className="h-8 w-8 text-slate-500" />
                  <p className="mt-3 text-sm font-semibold text-white">等待後臺輸出</p>
                  <p className="mt-1 text-xs leading-5 text-slate-400">完成四組點位後送出，這裡會顯示此地點相機共用的校正鳥瞰圖。</p>
                </div>
              )}

              {outputStatus === "processing" && (
                <div className={cn("absolute inset-0 z-10 flex flex-col items-center justify-center px-5 text-center text-white", outputArtifactId && "bg-slate-950/55 backdrop-blur-[1px]")}>
                  <Loader2 className="mb-3 h-7 w-7 animate-spin text-cyan-300" />
                  <p className="text-sm font-semibold">Calibration 正在轉換中</p>
                  <p className="mt-1 text-xs leading-5 text-slate-300">{outputArtifactId ? "目前仍顯示上一張可用鳥瞰圖；成功後才會原子替換。" : "後臺正在產生鳥瞰圖，完成後會自動顯示。"}</p>
                </div>
              )}

              {outputStatus === "error" && (
                <div className={cn("absolute inset-x-3 bottom-3 z-20 rounded-lg border border-amber-300/30 bg-slate-950/90 px-4 py-3 text-white shadow-xl backdrop-blur", !outputArtifactId && "inset-3 flex flex-col items-center justify-center text-center")}>
                  <div className={cn("flex gap-3", !outputArtifactId && "flex-col items-center")}><AlertTriangle className="h-6 w-6 shrink-0 text-amber-400" /><div><p className="text-sm font-semibold">鳥瞰圖轉換未完成</p><p className="mt-1 text-xs leading-5 text-slate-300">{outputError || "請確認控制點後重新送出。"}</p>{outputArtifactId && <p className="mt-1 text-[10px] text-slate-400">上一張成功結果仍可使用，未被這次失敗覆蓋。</p>}</div></div>
                </div>
              )}
            </div>
          </WorkspacePane>

      <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft xl:col-span-3">
        <div className="flex flex-col justify-between gap-1 border-b border-border px-3 py-2 sm:flex-row sm:items-center">
          <div>
            <h3 className="text-xs font-semibold">四點座標對照表</h3>
            <p className="mt-0.5 text-[10px] text-muted-foreground">點擊列，同步選取影像點與地圖點。</p>
          </div>
          <span className={cn(
            "w-fit rounded-full px-2.5 py-1 text-[11px] font-semibold",
            complete ? "bg-emerald-500/10 text-emerald-700" : "bg-amber-500/10 text-amber-700"
          )}>
            {completedPairs}／4 組已完成
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-[10px]">
            <thead className="bg-muted/45 text-[10px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-1.5 py-1">位置</th>
                <th className="px-1.5 py-1">影像點</th>
                <th className="px-1.5 py-1">X</th>
                <th className="px-1.5 py-1">Y</th>
                <th className="px-1.5 py-1">地理點</th>
                <th className="px-1.5 py-1">緯度</th>
                <th className="px-1.5 py-1">經度</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {POINT_ORDER.map((key) => {
                const meta = POINT_META[key];
                const point = points[key];
                return (
                  <tr
                    key={key}
                    onClick={() => setSelected(key)}
                    className={cn("cursor-pointer transition-colors hover:bg-muted/30", selected === key && "bg-accent/[0.07]")}
                  >
                    <td className="px-1.5 py-1 font-semibold" style={{ color: meta.color }}>{meta.position}</td>
                    <td className="px-1.5 py-1 font-mono font-bold uppercase">{meta.image}</td>
                    <td className="px-1 py-0.5"><CoordinateInput value={point.x} onChange={(value) => updatePoint(key, { x: value })} step="1" disabled={interactionLocked} /></td>
                    <td className="px-1 py-0.5"><CoordinateInput value={point.y} onChange={(value) => updatePoint(key, { y: value })} step="1" disabled={interactionLocked} /></td>
                    <td className="px-1.5 py-1 font-mono font-bold uppercase">{meta.earth}</td>
                    <td className="px-1 py-0.5"><CoordinateInput value={point.lat} onChange={(value) => updatePoint(key, { lat: value })} step="0.000001" disabled={interactionLocked} /></td>
                    <td className="px-1 py-0.5"><CoordinateInput value={point.lng} onChange={(value) => updatePoint(key, { lng: value })} step="0.000001" disabled={interactionLocked} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <footer className="flex flex-col justify-between gap-2 border-t border-border bg-muted/20 px-2.5 py-1.5 sm:flex-row sm:items-center">
          <p className="text-[10px] text-muted-foreground">
            {complete
              ? "四組座標已配對；送出後會更新此地點相機共用的校正，成功前保留目前結果。"
              : "請完成 lt／rt／lb／rb 與 lte／rte／lbe／rbe 的四組配對。"}
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" className="h-7 px-2 text-[10px]" onClick={resetSelected} disabled={interactionLocked}>
              <RotateCcw className="h-3.5 w-3.5" /> 清除此列
            </Button>
            <Button size="sm" className="h-7 px-2 text-[10px]" onClick={requestConversion} disabled={!videoUrl || !complete || interactionLocked || staleConflict}>
              <Send className="h-3.5 w-3.5" /> 儲存並轉換
            </Button>
          </div>
        </footer>
      </section>
        </div>
      </div>

    </div>
  );
}

function WorkspacePane({ number, title, icon: Icon, children, className }) {
  return (
    <section className={cn("min-w-0 overflow-hidden rounded-xl border border-border bg-card shadow-soft", className)}>
      <header className="flex items-start justify-between gap-3 border-b border-border px-3 py-3">
        <div className="flex items-start gap-2.5">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary text-[10px] font-bold text-primary-foreground">{number}</span>
          <div>
            <h3 className="flex items-center gap-1.5 text-sm font-semibold"><Icon className="h-3.5 w-3.5 text-accent" /> {title}</h3>
          </div>
        </div>
      </header>
      {children}
    </section>
  );
}

function ViewerButton({ label, active = false, onClick, children }) {
  return (
    <button
      type="button"
      className={cn(
        "rounded-md p-1.5 transition-colors hover:bg-white/15",
        active && "bg-white/20 text-cyan-200"
      )}
      onClick={onClick}
      aria-label={label}
      title={label}
    >
      {children}
    </button>
  );
}

function CoordinateInput({ value, onChange, step, disabled = false }) {
  return (
    <input
      type="number"
      step={step}
      disabled={disabled}
      value={value ?? ""}
      onClick={(event) => event.stopPropagation()}
      onChange={(event) => onChange(event.target.value === "" ? null : Number(event.target.value))}
      className="h-6 w-full min-w-[64px] rounded border border-input bg-background px-1 font-mono text-[9px] tabular-nums outline-none focus:border-primary focus:ring-1 focus:ring-primary disabled:cursor-not-allowed disabled:opacity-60"
    />
  );
}

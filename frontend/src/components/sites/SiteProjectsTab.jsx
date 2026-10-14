import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, ArrowRight, CheckCircle2, Clock3, Crosshair, Download, Film, Loader2, Plus, Trash2, Upload, X } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { hydrateReplacementAnalysis } from "@/lib/projectAnalysis";
import {
  ANALYSIS_STAGE_LABELS,
  ANALYSIS_STAGE_TOTAL,
  analysisIsReady,
  analysisProgress,
  analysisStatusLabel,
  analysisViewStatus,
} from "@/lib/analysisStatus";

const size = (bytes) => {
  const value = Number(bytes || 0);
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(2)} GB`;
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(value / 1024))} KB`;
};

const formatCreatedAt = (value) => {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-TW", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(date);
};

export default function SiteProjectsTab({ site }) {
  const navigate = useNavigate();
  const [uploads, setUploads] = useState([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteError, setDeleteError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const workersRef = useRef(new Map());

  const updateUpload = (id, changes) => {
    setUploads((current) => current.map((item) => item.id === id ? { ...item, ...changes } : item));
  };

  const applyAnalysisResult = (artifactId, result) => {
    const status = analysisViewStatus(result);
    const progress = analysisProgress(result.stages);
    updateUpload(artifactId, {
      status,
      analysisResult: result,
      analysisJobId: result.analysis_job?.id || null,
      pendingAnalysisJobId: result.pending_analysis_job?.id || null,
      runId: result.run?.id || result.pending_run?.id || null,
      projectId: result.project?.project_id || null,
      calibrationId: result.project?.calibration_id || null,
      currentStage: progress.current?.name || null,
      completedStages: progress.completed,
      analysisError: result.pending_analysis_job?.error_summary || result.analysis_job?.error_summary || result.calibration_job?.error_summary || "",
      pollError: "",
    });
  };

  const readAnalysisResult = async (artifactId) => {
    try {
      const result = await api.request(`/api/sites/${site.id}/project-results/${artifactId}`);
      applyAnalysisResult(artifactId, await hydrateReplacementAnalysis(result));
    } catch (error) {
      updateUpload(artifactId, { pollError: error.message || "無法取得分析進度" });
    }
  };

  useEffect(() => {
    api.request(`/api/sites/${site.id}/project-videos`).then((items) => {
      const projectVideos = items.map((item) => ({
        ...item,
        id: item.artifact_id,
        status: item.calibration_status === "active" ? "checking" : "calibration_required",
        progress: 100,
        source: "project",
        url: `/api/artifacts/${item.artifact_id}/content`,
        thumbnailUrl: item.thumbnail_artifact_id ? `/api/artifacts/${item.thumbnail_artifact_id}/content` : "",
      }));
      setUploads(projectVideos);
      projectVideos.forEach((item) => readAnalysisResult(item.artifact_id));
    }).finally(() => setLoading(false));
    return () => {
      uploads.forEach((item) => { if (item.url?.startsWith("blob:")) URL.revokeObjectURL(item.url); });
      workersRef.current.forEach((worker) => { worker.onmessage = null; });
    };
  }, [site.id]);

  useEffect(() => {
    const pending = uploads.filter((item) => ["checking", "queued", "running", "calibration_processing", "calibration_processing_ready", "recalculating_ready"].includes(item.status));
    if (!pending.length) return undefined;
    const timer = window.setTimeout(() => {
      pending.forEach((item) => readAnalysisResult(item.artifact_id));
    }, 60000);
    return () => window.clearTimeout(timer);
  }, [uploads, site.id]);

  const startUpload = (file) => {
    if (!file) return;
    const supported = file.type.startsWith("video/") || /\.(mp4|mov|m4v|webm|avi|mkv)$/i.test(file.name);
    if (!supported) return;
    const localId = crypto.randomUUID();
    const url = URL.createObjectURL(file);
    setUploads((current) => [{ id: localId, filename: file.name, size_bytes: file.size, source: "project", status: "uploading", progress: 0, url, created_at: new Date().toISOString() }, ...current]);
    setDialogOpen(false);
    const worker = new Worker(new URL("../../workers/calibrationUpload.worker.js", import.meta.url), { type: "module" });
    workersRef.current.set(localId, worker);
    worker.onmessage = ({ data }) => {
      if (data.type === "progress") updateUpload(localId, { progress: data.progress, status: data.progress >= 100 ? "initializing" : "uploading" });
      if (data.type === "done") {
        setUploads((current) => current.map((item) => item.id === localId ? {
          ...item,
          ...data.payload,
          id: data.payload.artifact_id,
          artifact_id: data.payload.artifact_id,
          status: "checking",
          progress: 100,
          analysisJobId: data.payload.analysis_job_id,
          runId: data.payload.run_id,
          thumbnailUrl: data.payload.thumbnail_artifact_id ? `/api/artifacts/${data.payload.thumbnail_artifact_id}/content` : "",
        } : item));
        worker.terminate(); workersRef.current.delete(localId);
        void api.request(`/api/sites/${site.id}/project-videos`).then((items) => {
          const uploadedVideo = items.find((item) => item.artifact_id === data.payload.artifact_id);
          if (uploadedVideo?.created_at) {
            updateUpload(data.payload.artifact_id, { created_at: uploadedVideo.created_at });
          }
        }).catch(() => null);
        if (data.payload.project_id) {
          void (async () => {
            try {
              const calibration = await api.request(`/api/projects/${data.payload.project_id}/calibration`);
              if (calibration.status !== "active") {
                navigate(`/sites/${site.id}/projects/${data.payload.project_id}/calibration`);
                return;
              }
              const job = await api.request(`/api/projects/${data.payload.project_id}/analysis`, { method: "POST" });
              updateUpload(data.payload.artifact_id, {
                status: job.status,
                analysisJobId: job.analysis_job_id,
                runId: job.run_id,
                projectId: job.project_id,
              });
            } catch (error) {
              if (error.status === 409) {
                try {
                  const currentCalibration = await api.request(`/api/projects/${data.payload.project_id}/calibration`);
                  if (currentCalibration.status === "active") {
                    updateUpload(data.payload.artifact_id, { status: "queued" });
                    return;
                  }
                } catch {
                  // The original 409 is more useful than a follow-up status lookup failure.
                }
                navigate(`/sites/${site.id}/projects/${data.payload.project_id}/calibration`);
                return;
              }
              updateUpload(data.payload.artifact_id, {
                status: "error",
                error: error.message || "無法建立完整分析工作",
              });
            }
          })();
        }
      }
      if (data.type === "error") {
        setUploads((current) => current.map((item) => item.id === localId ? { ...item, status: "error", error: data.message } : item));
        worker.terminate(); workersRef.current.delete(localId);
      }
    };
    worker.postMessage({ file, siteId: site.id });
  };

  const deleteProject = async () => {
    const projectId = deleteTarget?.projectId || deleteTarget?.project_id;
    if (!projectId || deleting) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await api.request(`/api/projects/${projectId}`, { method: "DELETE" });
      setUploads((current) => current.filter((item) => (item.projectId || item.project_id) !== projectId));
      setDeleteTarget(null);
    } catch (error) {
      setDeleteError(error.message || "無法刪除 Project");
    } finally {
      setDeleting(false);
    }
  };

  const canDeleteProjects = ["owner", "admin"].includes(site.membership_role);

  return <div className="space-y-5">
    <header className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end"><div><h3 className="font-display text-lg font-bold">專案分析影片</h3></div><Button size="sm" onClick={() => setDialogOpen(true)}><Plus className="h-4 w-4" /> 新增 Project</Button></header>
    {loading ? <div className="flex justify-center py-20"><Loader2 className="h-7 w-7 animate-spin text-primary" /></div> : uploads.length === 0 ? <button onClick={() => setDialogOpen(true)} className="flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed border-border bg-muted/15 px-5 py-16 text-center hover:border-primary/40"><Film className="h-10 w-10 text-muted-foreground/35" /><p className="mt-4 text-sm font-semibold">尚無 Project</p><p className="mt-1 text-xs text-muted-foreground">上傳來源影片建立 Project，接著設定四組 Calibration 控制點。</p></button> : <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">{uploads.map((item) => {
      const ready = analysisIsReady(item.status);
      const analysisLocked = ["checking", "queued", "running"].includes(item.status);
      const needsCalibration = ["calibration_required", "calibration_processing", "calibration_failed"].includes(item.status);
      const calibrationNotice = ["calibration_processing_ready", "calibration_failed_ready"].includes(item.status);
      const canOpen = Boolean(item.artifact_id) && !["uploading", "initializing", "error"].includes(item.status) && !analysisLocked;
      const hideStageLabel = item.currentStage === "pipeline_audit";
      const stageLabel = item.currentStage && !hideStageLabel ? ANALYSIS_STAGE_LABELS[item.currentStage] || item.currentStage : "";
      const projectId = item.projectId || item.project_id;
      return <article key={item.id} className="group overflow-hidden rounded-xl border border-border bg-card shadow-soft transition-all hover:-translate-y-0.5 hover:border-primary/35 hover:shadow-md">
      <button
        type="button"
        disabled={!canOpen}
        onClick={() => navigate(needsCalibration
          ? `/sites/${site.id}/projects/${item.projectId || item.project_id}/calibration`
          : `/sites/${site.id}/projects/${item.artifact_id || item.id}`)}
        className="block w-full text-left disabled:cursor-not-allowed"
        aria-label={canOpen ? `${needsCalibration ? "設定 Calibration" : "查看分析結果"} ${item.filename}` : analysisLocked ? `${item.filename} 正在完整分析，尚不可查看結果` : `${item.filename} 尚在上傳`}
      >
      <div className="relative aspect-video overflow-hidden bg-slate-950">
        <VideoThumbnail src={item.url} thumbnailUrl={item.thumbnailUrl} name={item.filename} />
        {["uploading", "initializing"].includes(item.status) && <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-950/65 px-6 text-white backdrop-blur-[1px]"><Upload className="h-6 w-6" /><strong className="mt-2 text-2xl tabular-nums">{item.progress}%</strong><span className="mt-1 text-xs">{item.status === "initializing" ? "驗證影片並建立分析工作" : "背景上傳中"}</span><div className="mt-4 h-1.5 w-full overflow-hidden rounded-full bg-white/25"><div className="h-full rounded-full bg-cyan-300 transition-[width]" style={{ width: `${item.progress}%` }} /></div></div>}
        {needsCalibration && <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-full bg-amber-500/95 px-2.5 py-1 text-[11px] font-semibold text-slate-950">{item.status === "calibration_processing" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Crosshair className="h-3.5 w-3.5" />} {analysisStatusLabel(item.status)}</span>}
        {calibrationNotice && <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-full bg-amber-500/95 px-2.5 py-1 text-[11px] font-semibold text-slate-950">{item.status === "calibration_processing_ready" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <AlertTriangle className="h-3.5 w-3.5" />} {analysisStatusLabel(item.status)}</span>}
        {["queued", "running", "checking"].includes(item.status) && <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-full bg-sky-600/90 px-2.5 py-1 text-[11px] font-semibold text-white"><Loader2 className="h-3.5 w-3.5 animate-spin" /> {analysisStatusLabel(item.status)}</span>}
        {analysisLocked && <AnalysisPulse currentStage={stageLabel} hideCurrentStage={hideStageLabel} completedStages={item.completedStages} />}
        {ready && !calibrationNotice && <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-full bg-emerald-600/90 px-2.5 py-1 text-[11px] font-semibold text-white"><CheckCircle2 className="h-3.5 w-3.5" /> {analysisStatusLabel(item.status)}</span>}
        {["error", "failed", "cancelled", "inconsistent"].includes(item.status) && <div className="absolute inset-0 flex flex-col items-center justify-center bg-destructive/80 p-5 text-center text-white"><AlertTriangle className="h-6 w-6" /><p className="mt-2 text-xs font-semibold">{item.error || item.analysisError || analysisStatusLabel(item.status)}</p></div>}
      </div>
      <div className="p-4"><p className="truncate font-semibold" title={item.filename}>{item.filename}</p><div className="mt-2 flex items-center justify-between gap-3 text-xs text-muted-foreground"><span>{size(item.size_bytes)}</span><span className="truncate text-right">{stageLabel || analysisStatusLabel(item.status)}</span></div>{formatCreatedAt(item.created_at) && <p className="mt-2 text-[11px] text-muted-foreground">建立時間：{formatCreatedAt(item.created_at)}</p>}{["queued", "running"].includes(item.status) && <div className="mt-3"><div className="flex items-center justify-between text-[11px] text-muted-foreground"><span className="inline-flex items-center gap-1"><Clock3 className="h-3.5 w-3.5" />完整 Pipeline</span><span>{item.completedStages || 0}／{ANALYSIS_STAGE_TOTAL}</span></div><div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${Math.round(((item.completedStages || 0) / ANALYSIS_STAGE_TOTAL) * 100)}%` }} /></div></div>}{item.pollError && <p className="mt-2 text-[11px] text-amber-700">{item.pollError}，系統會繼續重試。</p>}{canOpen && <div className="mt-4 flex items-center justify-between border-t border-border pt-3 text-xs font-semibold text-primary"><span>{analysisStatusLabel(item.status)}</span><span className="inline-flex items-center gap-1 transition-transform group-hover:translate-x-0.5">{needsCalibration ? "設定 Calibration" : ready ? "查看分析結果" : "查看分析進度"} <ArrowRight className="h-3.5 w-3.5" /></span></div>}</div>
      </button>
      {projectId && <div className="grid grid-cols-3 gap-1.5 border-t border-border bg-muted/15 p-2">
        <Button type="button" size="sm" variant="outline" className="h-8 min-w-0 px-2 text-[10px] text-destructive hover:bg-destructive/10 hover:text-destructive" disabled={!canDeleteProjects} title={canDeleteProjects ? "刪除 Project" : "僅 owner、admin 可以刪除 Project"} onClick={() => { setDeleteError(""); setDeleteTarget(item); }}>
          <Trash2 className="h-3.5 w-3.5" /> 刪除
        </Button>
        <Button type="button" size="sm" variant="outline" className="h-8 min-w-0 px-2 text-[10px]" disabled title="SUMO 導出功能尚未提供">
          <Download className="h-3.5 w-3.5" /> 導出 SUMO
        </Button>
        <Button type="button" size="sm" variant="outline" className="h-8 min-w-0 px-2 text-[10px]" disabled title="VISSIM 導出功能尚未提供">
          <Download className="h-3.5 w-3.5" /> 導出 VISSIM
        </Button>
      </div>}
    </article>})}</div>}

    {dialogOpen && <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/55 p-4 backdrop-blur-sm"><div role="dialog" aria-modal="true" className="w-full max-w-lg rounded-2xl border border-border bg-card p-6 shadow-float"><div className="flex items-start justify-between"><div><h3 className="font-display text-lg font-bold">新增 Project</h3><p className="mt-1 text-sm text-muted-foreground">上傳一支來源影片建立 Project；完成後先設定這個 Project 的 Calibration v1，再由系統啟動完整分析。</p></div><button onClick={() => setDialogOpen(false)} className="rounded-md p-2 text-muted-foreground hover:bg-muted"><X className="h-5 w-5" /></button></div><label className="mt-5 flex cursor-pointer flex-col items-center rounded-xl border-2 border-dashed border-border bg-muted/20 px-6 py-12 text-center hover:border-primary/50"><Upload className="h-8 w-8 text-primary" /><span className="mt-3 text-sm font-semibold">選擇來源影片</span><span className="mt-1 text-xs text-muted-foreground">MP4、MOV、WebM、AVI 或 MKV</span><input type="file" accept="video/*,.mkv" className="hidden" onChange={(event) => startUpload(event.target.files?.[0])} /></label></div></div>}

    {deleteTarget && <div className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/55 p-4 backdrop-blur-sm"><div role="alertdialog" aria-modal="true" aria-labelledby="delete-project-title" className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-float">
      <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-destructive/10 text-destructive"><Trash2 className="h-5 w-5" /></div>
      <h3 id="delete-project-title" className="mt-4 font-display text-lg font-bold">刪除這個 Project？</h3>
      <p className="mt-2 text-sm leading-6 text-muted-foreground"><strong className="text-foreground">{deleteTarget.filename}</strong> 將從專案清單移除；排隊中或執行中的分析會取消，既有結果與檔案仍保留供稽核與復原。</p>
      {deleteError && <p className="mt-4 rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{deleteError}</p>}
      <div className="mt-6 flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => { setDeleteTarget(null); setDeleteError(""); }} disabled={deleting}>取消</Button><Button type="button" variant="destructive" onClick={deleteProject} disabled={deleting}>{deleting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />} {deleting ? "刪除中" : "確認刪除"}</Button></div>
    </div></div>}
  </div>;
}

function VideoThumbnail({ src, thumbnailUrl, name }) {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");

  const draw = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !video.videoWidth || !video.videoHeight) return;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    setReady(true);
  };

  const seek = () => {
    const video = videoRef.current;
    if (!video) return;
    const target = Number.isFinite(video.duration) && video.duration > 0 ? Math.min(0.04, video.duration / 2) : 0.01;
    try { video.currentTime = target; } catch { draw(); }
  };

  if (thumbnailUrl) return <img src={thumbnailUrl} alt={`${name} 第一幀縮圖`} className="h-full w-full object-cover" />;

  return <div className="h-full w-full">
    <canvas ref={canvasRef} className={cn("h-full w-full object-cover", !ready && "opacity-0")} aria-label={`${name} 第一幀縮圖`} />
    {!ready && !error && <div className="absolute inset-0 flex items-center justify-center text-slate-400"><Loader2 className="h-6 w-6 animate-spin" /></div>}
    {error && <div className="absolute inset-0 flex flex-col items-center justify-center px-5 text-center text-slate-300"><Film className="h-7 w-7" /><p className="mt-2 text-xs">無法產生縮圖</p></div>}
    <video ref={videoRef} src={src} muted playsInline preload="auto" className="fixed -left-[9999px] top-0 h-px w-px opacity-0 pointer-events-none" onLoadedMetadata={seek} onLoadedData={draw} onCanPlay={draw} onSeeked={draw} onError={() => setError("瀏覽器無法解碼")} />
  </div>;
}

function AnalysisPulse({ currentStage, hideCurrentStage = false, completedStages }) {
  const completed = Number(completedStages || 0);
  const hasCheckpoints = completed > 0;
  const progressWidth = hasCheckpoints
    ? `${Math.max(8, Math.min(100, (completed / ANALYSIS_STAGE_TOTAL) * 100))}%`
    : "38%";

  return <div className="absolute inset-0 flex flex-col justify-end bg-gradient-to-t from-slate-950/95 via-slate-950/62 to-slate-950/25 p-4 text-white backdrop-blur-[1px]">
    <div className="rounded-xl border border-cyan-200/20 bg-slate-950/70 p-3 shadow-2xl shadow-cyan-950/40">
      <div className="flex items-center justify-between gap-3">
        <span className="inline-flex items-center gap-2 text-xs font-semibold"><span className="relative flex h-2.5 w-2.5"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-cyan-300 opacity-75" /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-cyan-200" /></span>完整分析執行中</span>
        <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan-200" />
      </div>
      {!hideCurrentStage && <p className="mt-2 truncate text-[11px] text-slate-200">{currentStage || "Worker 已接手工作，正在準備第一個計算階段"}</p>}
      <div className="relative mt-3 h-2 overflow-hidden rounded-full bg-slate-700/90 ring-1 ring-white/10">
        <div className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-cyan-500 via-sky-300 to-cyan-200 shadow-[0_0_16px_rgba(103,232,249,0.85)] animate-pulse" style={{ width: progressWidth }} />
        {!hasCheckpoints && <div className="absolute inset-y-0 left-0 w-[60%] animate-pulse bg-gradient-to-r from-transparent via-white/35 to-transparent" />}
      </div>
      <div className="mt-2 flex items-center justify-between text-[10px] text-slate-300"><span>分析完成前暫時不能查看結果</span><span className="font-medium tabular-nums text-cyan-100">{hasCheckpoints ? `${completed} / ${ANALYSIS_STAGE_TOTAL} checkpoint` : "持續確認中"}</span></div>
    </div>
  </div>;
}

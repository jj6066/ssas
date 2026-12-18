import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Clock3, Crosshair, FolderKanban, Loader2 } from "lucide-react";
import { api } from "@/api/client";
import PagePlaceholder from "@/components/PagePlaceholder";
import AnalysisFailureActions from "@/components/sites/project/AnalysisFailureActions";
import PhysicalTimePanel from "@/components/sites/PhysicalTimePanel";
import ProjectWorkspace from "@/components/sites/ProjectWorkspace";
import { Button } from "@/components/ui/button";
import {
  ANALYSIS_STAGE_LABELS,
  ANALYSIS_STAGE_TOTAL,
  analysisIsReady,
  latestAnalysisJob,
  analysisProgress,
  analysisStatusLabel,
  analysisViewStatus,
} from "@/lib/analysisStatus";
import { buildBirdEyeBackgrounds } from "@/lib/birdEyeBackgrounds";
import { runMediaUrls } from "@/lib/runStreams";
import { hydrateReplacementAnalysis } from "@/lib/projectAnalysis";

function buildProject(site, result, artifacts = [], artifactCatalog = { status: "success", error: "" }) {
  const artifact = result.project;
  const runId = result.run?.id || null;
  return {
    id: artifact.artifact_id,
    projectId: artifact.project_id,
    name: artifact.filename || "未命名影片",
    video: artifact.filename || "未命名影片",
    videoUrl: `/api/artifacts/${artifact.artifact_id}/content`,
    aerialmapUrl: result.run?.aerialmap_artifact_id
      ? `/api/artifacts/${result.run.aerialmap_artifact_id}/content`
      : "",
    birdEyeBackgrounds: buildBirdEyeBackgrounds(site.casename, runId, result.run?.aerialmap_artifact_id, artifacts),
    sizeBytes: artifact.size_bytes,
    source: "project",
    status: result.run?.status || artifact.project_status,
    calibration: artifact.calibration_status === "active" ? "Calibration v1" : "Calibration 待設定",
    calibrationId: artifact.calibration_id || null,
    run: runId,
    casename: site.casename || null,
    completedAt: result.run?.finished_at || result.run?.started_at || result.run?.queued_at,
    fps: artifact.fps,
    width: artifact.width,
    height: artifact.height,
    frameCount: artifact.frame_count,
    durationSeconds: artifact.duration_seconds,
    trackCount: result.track_count,
    observationCount: result.observation_count,
    stages: result.stages || [],
    artifactCatalog,
    streams: {
      tracking: runMediaUrls(site.casename, runId, "tracking", artifacts),
      aerial: runMediaUrls(site.casename, runId, "aerial", artifacts),
    },
  };
}

export default function ProjectResult() {
  const { siteId, projectId } = useParams();
  const navigate = useNavigate();
  const [refreshKey, setRefreshKey] = useState(0);
  const [state, setState] = useState({ loading: true, site: null, result: null, project: null, error: "" });

  useEffect(() => {
    let active = true;
    let timer = null;
    let loadedSite = null;

    const load = async () => {
      try {
        const [site, rawResult] = await Promise.all([
          loadedSite ? Promise.resolve(loadedSite) : api.entities.Site.get(siteId),
          api.request(`/api/sites/${siteId}/project-results/${projectId}`),
        ]);
        if (!active) return;
        loadedSite = site;
        const result = await hydrateReplacementAnalysis(rawResult);
        if (!active) return;
        let artifacts = [];
        let artifactCatalog = { status: "success", error: "" };
        if (result.run?.id) {
          try {
            artifacts = await api.request(`/api/runs/${result.run.id}/artifacts`);
          } catch (error) {
            artifactCatalog = {
              status: "error",
              error: error.message || "無法載入播放清單",
            };
          }
        }
        if (!active) return;
        const viewStatus = analysisViewStatus(result);
        setState({ loading: false, site, result, project: buildProject(site, result, artifacts, artifactCatalog), error: "" });
        if (result.physical_time?.status === "recognizing_time" || (result.physical_time?.status === "time_confirmed" && !latestAnalysisJob(result)) || ["checking", "queued", "running", "calibration_processing", "calibration_processing_ready", "recalculating_ready"].includes(viewStatus)) {
          timer = window.setTimeout(load, document.hidden ? 10000 : 3000);
        }
      } catch (error) {
        if (!active) return;
        setState((current) => ({
          ...current,
          loading: false,
          error: error.message || "無法載入分析結果",
        }));
        timer = window.setTimeout(load, document.hidden ? 15000 : 5000);
      }
    };

    load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [projectId, siteId, refreshKey]);

  if (state.loading) {
    return <div className="flex items-center justify-center py-24"><div className="h-8 w-8 animate-spin rounded-full border-4 border-muted border-t-primary" /></div>;
  }

  if (!state.site || !state.project || !state.result) {
    return <div className="space-y-4"><PagePlaceholder icon={FolderKanban} title="無法開啟分析結果" description={state.error} /><div className="flex justify-center"><Button onClick={() => navigate(`/sites/${siteId}`)}>返回調查地點</Button></div></div>;
  }

  const timePanel = state.result.physical_time?.status === "time_confirmed" ? null : <PhysicalTimePanel videoId={state.result.project.video_asset_id} time={state.result.physical_time} canWrite={["owner", "admin", "analyst"].includes(state.site.membership_role)} onSaved={() => setRefreshKey((value) => value + 1)} />;
  const timeBlocked = state.result.physical_time && state.result.physical_time.status !== "time_confirmed";
  if (timeBlocked && !analysisIsReady(analysisViewStatus(state.result))) {
    return <div className="mx-auto max-w-4xl space-y-4"><h1 className="text-xl font-bold">{state.project.name}</h1>{timePanel}<Button variant="outline" onClick={() => navigate(`/sites/${siteId}?tab=projects`)}>返回專案影片</Button></div>;
  }
  const failureActions = <AnalysisFailureActions site={state.site} result={state.result} onRefresh={() => setRefreshKey((value) => value + 1)} onDeleted={() => navigate(`/sites/${siteId}?tab=projects`)} />;
  const viewStatus = analysisViewStatus(state.result);
  if (["calibration_required", "calibration_processing", "calibration_failed"].includes(viewStatus)) {
    return <div className="space-y-4">{timePanel}<CalibrationGatePage
      result={state.result}
      status={viewStatus}
      onBack={() => navigate(`/sites/${siteId}?tab=projects`)}
      onConfigure={() => navigate(`/sites/${siteId}/projects/${state.result.project.project_id}/calibration`)}
    /></div>;
  }
  if (!analysisIsReady(viewStatus)) {
    return <div className="space-y-4">{timePanel}{failureActions}<AnalysisProgressPage
      result={state.result}
      status={viewStatus}
      transientError={state.error}
      onBack={() => navigate(`/sites/${siteId}?tab=projects`)}
    /></div>;
  }

  return (
    <div className="space-y-4">{timePanel}{failureActions}<ProjectWorkspace
      key={state.project.run || state.project.projectId}
      site={state.site}
      project={state.project}
      onEditCalibration={() => navigate(`/sites/${siteId}/projects/${state.project.projectId}/calibration`)}
    /></div>
  );
}

function AnalysisProgressPage({ result, status, transientError, onBack }) {
  const { latest, completed, current } = analysisProgress(result.stages);
  const job = latestAnalysisJob(result);
  const terminalError = ["failed", "cancelled", "inconsistent", "unavailable"].includes(status);
  const title = terminalError ? analysisStatusLabel(status) : status === "queued" ? "影片已上傳，等待分析" : "正在執行完整分析";
  const description = terminalError
    ? job?.error_summary || (status === "inconsistent" ? "分析 Job 已完成，但 Run 尚未進入待人工 QA 狀態。" : analysisStatusLabel(status))
    : current ? `目前階段：${ANALYSIS_STAGE_LABELS[current.name] || current.name}` : "分析工作已建立，等待 Worker 取得工作。";
  const percent = Math.round((completed / ANALYSIS_STAGE_TOTAL) * 100);

  return <div className="mx-auto max-w-5xl space-y-5">
    <section className="overflow-hidden rounded-2xl border border-border bg-card shadow-soft">
      <div className="flex flex-col gap-5 p-6 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 gap-4">
          <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${terminalError ? "bg-destructive/10 text-destructive" : "bg-primary/10 text-primary"}`}>
            {terminalError ? <AlertTriangle className="h-5 w-5" /> : <Loader2 className="h-5 w-5 animate-spin" />}
          </span>
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{result.project?.filename || "專案影片"}</p>
            <h1 className="mt-1 font-display text-xl font-bold">{title}</h1>
            <p className={`mt-2 text-sm ${terminalError ? "text-destructive" : "text-muted-foreground"}`}>{description}</p>
            {transientError && !terminalError && <p className="mt-2 text-xs text-amber-700">{transientError}，系統會自動重新連線。</p>}
          </div>
        </div>
        <Button variant="outline" onClick={onBack}>返回專案影片</Button>
      </div>
      {!terminalError && <div className="border-t border-border px-6 py-4">
        <div className="flex items-center justify-between text-xs font-semibold"><span className="inline-flex items-center gap-1.5"><Clock3 className="h-4 w-4 text-primary" />完整 Pipeline</span><span>{completed}／{ANALYSIS_STAGE_TOTAL}　{percent}%</span></div>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} /></div>
      </div>}
    </section>

    <section className="rounded-2xl border border-border bg-card p-5 shadow-soft">
      <h2 className="font-display text-base font-bold">分析階段</h2>
      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        {Object.entries(ANALYSIS_STAGE_LABELS).map(([name, label]) => {
          const stage = latest.find((item) => item.name === name);
          const done = ["succeeded", "skipped"].includes(stage?.status);
          const running = stage?.status === "running";
          const failed = stage?.status === "failed";
          return <div key={name} className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 text-sm ${running ? "border-primary/40 bg-primary/[0.04]" : failed ? "border-destructive/30 bg-destructive/[0.04]" : "border-border"}`}>
            {done ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" /> : running ? <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" /> : failed ? <AlertTriangle className="h-4 w-4 shrink-0 text-destructive" /> : <span className="h-4 w-4 shrink-0 rounded-full border-2 border-muted-foreground/25" />}
            <span className={stage ? "font-medium" : "text-muted-foreground"}>{label}</span>
          </div>;
        })}
      </div>
    </section>
  </div>;
}

function CalibrationGatePage({ result, status, onBack, onConfigure }) {
  const processing = status === "calibration_processing";
  const failed = status === "calibration_failed";
  const job = result.calibration_job;
  const title = processing ? "Calibration 正在轉換中" : failed ? "Calibration 轉換未完成" : "請先設定 Project Calibration";
  const description = processing
    ? "後臺正在產生鳥瞰圖；成功後會自動建立完整分析工作。"
    : failed
      ? job?.error_summary || "上一個轉換工作失敗，來源影片與已成功資料仍然保留。"
      : "這支來源影片已建立 Project。完成 LT／RT／LB／RB 四組控制點後，系統才會開始第一次完整分析。";

  return <div className="mx-auto max-w-3xl space-y-5">
    <section className="rounded-2xl border border-border bg-card p-6 shadow-soft">
      <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 gap-4">
          <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${failed ? "bg-destructive/10 text-destructive" : "bg-amber-500/10 text-amber-700"}`}>
            {processing ? <Loader2 className="h-5 w-5 animate-spin" /> : failed ? <AlertTriangle className="h-5 w-5" /> : <Crosshair className="h-5 w-5" />}
          </span>
          <div><p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{result.project?.filename || "Project 來源影片"}</p><h1 className="mt-1 font-display text-xl font-bold">{title}</h1><p className={`mt-2 text-sm leading-6 ${failed ? "text-destructive" : "text-muted-foreground"}`}>{description}</p></div>
        </div>
        <Button onClick={onConfigure}>{processing ? "查看轉換進度" : "設定 Calibration"}</Button>
      </div>
      <div className="mt-5 border-t border-border pt-4"><Button variant="ghost" onClick={onBack}>返回專案影片</Button></div>
    </section>
  </div>;
}

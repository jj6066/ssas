import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ArrowRight, Clock3 } from "lucide-react";
import { api } from "@/api/client";
import PngExportButton from "@/components/ui/PngExportButton";
import { cn } from "@/lib/utils";
import BirdEyeBackgroundSelector from "./BirdEyeBackgroundSelector";
import SynchronizedHlsPlayer from "./SynchronizedHlsPlayer";

const SEVERITY_ORDER = { critical: 4, high: 3, moderate: 2, low: 1 };
const SEVERITY_LABEL = { critical: "極高", high: "高", moderate: "中", low: "低" };
const SEVERITY_TONE = {
  critical: "border-red-300 bg-red-500/15 text-red-800",
  high: "border-red-200 bg-red-500/10 text-red-700",
  moderate: "border-amber-200 bg-amber-500/10 text-amber-700",
  low: "border-emerald-200 bg-emerald-500/10 text-emerald-700",
};

function timecode(seconds) {
  if (!Number.isFinite(Number(seconds))) return "—";
  const value = Math.max(0, Number(seconds));
  return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
}

export default function AnalysisOverview({ project, onOpenTab, controlsTarget = null }) {
  const [showObservation, setShowObservation] = useState(false);
  const [observation, setObservation] = useState(null);
  const [observationError, setObservationError] = useState("");

  useEffect(() => {
    let active = true;
    setObservation(null);
    setObservationError("");
    if (!project.projectId) return undefined;
    api.request(`/api/projects/${project.projectId}/calibration`).then((data) => {
      if (!active) return;
      if (data.calibration_id !== project.calibrationId) throw new Error("校正資料已變更，無法顯示此分析的觀察區域");
      const points = ["lt", "rt", "rb", "lb"].map((key) => data.image_control_points?.[key]);
      if (!points.every((p) => p && Number.isFinite(p.x) && Number.isFinite(p.y))) throw new Error("缺少觀察區域校正座標");
      setObservation({ points });
    }).catch((error) => { if (active) setObservationError(error.message || "無法載入觀察區域"); });
    return () => { active = false; };
  }, [project.projectId, project.calibrationId]);

  const trendRef = useRef(null);
  const riskRef = useRef(null);
  const [state, setState] = useState({ loading: true, error: "", warning: "", traffic: null, conflicts: null });

  useEffect(() => {
    if (!project.run) return undefined;
    let active = true;
    Promise.allSettled([
      api.request(`/api/runs/${project.run}/traffic-analysis?bucket_seconds=900`),
      api.request(`/api/runs/${project.run}/conflicts?limit=100&offset=0`),
    ]).then(([trafficResult, conflictsResult]) => {
      if (!active) return;
      const traffic = trafficResult.status === "fulfilled" ? trafficResult.value : null;
      const conflicts = conflictsResult.status === "fulfilled" ? conflictsResult.value : null;
      const failures = [trafficResult, conflictsResult]
        .filter((result) => result.status === "rejected")
        .map((result) => result.reason?.message || "資料載入失敗");
      setState({
        loading: false,
        error: !traffic && !conflicts ? failures.join("；") || "無法載入分析總覽" : "",
        warning: traffic && conflicts ? "" : failures.join("；"),
        traffic,
        conflicts,
      });
    });
    return () => { active = false; };
  }, [project.run]);

  const flow = useMemo(() => (state.traffic?.intervals || []).map((row) => ({ time: timecode(row.interval_start_seconds), vehicles: Number(row.crossing_count ?? row.observed_vehicle_count ?? 0) })), [state.traffic]);
  const events = state.conflicts?.items || [];
  const risk = useMemo(() => {
    const counts = events.reduce((result, event) => {
      const key = event.severity || "low";
      result[key] = (result[key] || 0) + 1;
      return result;
    }, {});
    return ["critical", "high", "moderate", "low"].filter((key) => counts[key]).map((key) => ({ level: SEVERITY_LABEL[key], count: counts[key] }));
  }, [events]);
  const highestRisk = useMemo(() => [...events].sort((left, right) => (SEVERITY_ORDER[right.severity] || 0) - (SEVERITY_ORDER[left.severity] || 0)).slice(0, 3), [events]);
  const tracking = project.streams?.tracking || [];
  const aerial = project.streams?.aerial || [];
  const artifactCatalog = project.artifactCatalog || { status: "success", error: "" };
  const aerialEmptyMessage = artifactCatalog.status === "error"
    ? "無法載入播放清單"
    : `${project.birdEyeLabel || "鳥瞰圖"}影片尚未發布`;

  if (state.loading) return <OverviewState>正在載入分析總覽…</OverviewState>;
  if (state.error) return <OverviewState tone="error">{state.error}</OverviewState>;

  return (
    <>
      {controlsTarget && createPortal(<BirdEyeBackgroundSelector project={project} compact>
      <div className="flex shrink-0 items-center gap-3 text-xs"><label className="flex cursor-pointer items-center gap-2"><input type="checkbox" checked={showObservation} onChange={(event) => setShowObservation(event.target.checked)} disabled={!observation} className="accent-primary" />觀察區域</label>{observationError && <span className="text-amber-700">{observationError}</span>}</div>
      </BirdEyeBackgroundSelector>, controlsTarget)}
    <div className="flex h-[calc(100dvh-110px)] min-h-0 flex-col gap-3 overflow-hidden">
      {state.warning && <div className="shrink-0 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">部分總覽資料無法載入：{state.warning}</div>}
      <div className="h-[60%] min-h-[390px] shrink-0"><SynchronizedHlsPlayer leftUrl={tracking} rightUrl={aerial} leftTitle="車輛 ID 影片" rightTitle={`鳥瞰圖 · ${project.birdEyeLabel || "模擬空拍圖"}`} rightStream={project.birdEyeStyle || "aerial"} rightEmptyMessage={aerialEmptyMessage} frameRate={project.fps} sourceWidth={project.width} sourceHeight={project.height} observationRegion={showObservation ? observation : null} selectedId={null} compact /></div>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1.35fr)_minmax(230px,.7fr)_minmax(270px,.78fr)] gap-3">
        <section ref={trendRef} className="flex min-h-0 flex-col rounded-xl border border-border bg-card p-3.5 shadow-soft">
          <div className="flex shrink-0 items-start justify-between gap-3"><div><h3 className="font-display text-base font-bold">全時段交通量趨勢</h3><p className="mt-0.5 text-xs text-muted-foreground">15 分鐘彙整 · 正式計數線</p></div><div className="flex items-center gap-2"><Clock3 className="h-4 w-4 text-accent" /><PngExportButton targetRef={trendRef} filename="analysis-overview-flow" /></div></div>
          <div className="mt-2 min-h-0 flex-1">{flow.length ? <ResponsiveContainer width="100%" height="100%"><AreaChart data={flow}><defs><linearGradient id="flowFill" x1="0" y1="0" x2="0" y2="1"><stop offset="5%" stopColor="#2394ae" stopOpacity={0.35} /><stop offset="95%" stopColor="#2394ae" stopOpacity={0.02} /></linearGradient></defs><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="time" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip /><Area type="monotone" dataKey="vehicles" name="車輛" stroke="#2394ae" strokeWidth={2} fill="url(#flowFill)" /></AreaChart></ResponsiveContainer> : <PanelEmpty>尚無正式計數線資料</PanelEmpty>}</div>
        </section>
        <section ref={riskRef} className="flex min-h-0 flex-col rounded-xl border border-border bg-card p-3.5 shadow-soft">
          <div className="flex shrink-0 items-start justify-between gap-3"><div><h3 className="font-display text-base font-bold">衝突嚴重程度</h3><p className="mt-0.5 text-xs text-muted-foreground">共 {events.length.toLocaleString()} 件目前事件</p></div><PngExportButton targetRef={riskRef} filename="analysis-overview-conflict-severity" /></div>
          <div className="mt-2 min-h-0 flex-1">{risk.length ? <ResponsiveContainer width="100%" height="100%"><BarChart data={risk} layout="vertical" margin={{ left: 0, right: 8 }}><CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e5e7eb" /><XAxis type="number" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis type="category" dataKey="level" width={28} tick={{ fontSize: 11 }} axisLine={false} tickLine={false} /><Tooltip /><Bar dataKey="count" name="事件" fill="#df5a57" radius={[0, 5, 5, 0]} /></BarChart></ResponsiveContainer> : <PanelEmpty>尚無衝突事件</PanelEmpty>}</div>
          <button onClick={() => onOpenTab("conflicts")} className="mt-1.5 flex w-full shrink-0 items-center justify-between rounded-lg bg-secondary/70 px-3 py-2 text-xs font-semibold text-primary hover:bg-secondary">查看全部衝突事件 <ArrowRight className="h-3.5 w-3.5" /></button>
        </section>
        <section className="min-h-0 overflow-hidden rounded-xl border border-border bg-card shadow-soft">
          <div className="flex items-center justify-between gap-3 border-b border-border px-3.5 py-3"><h3 className="font-display text-sm font-bold">高風險事件</h3><span className="text-[10px] text-muted-foreground">{highestRisk.length} / {events.length}</span></div>
          {highestRisk.length ? <div className="divide-y divide-border">{highestRisk.map((event) => <div key={event.id} className="grid grid-cols-[74px_1fr_auto] items-center gap-2 px-3.5 py-2"><span className="truncate font-mono text-[10px] font-bold text-accent">CF-{String(event.id).slice(0, 8).toUpperCase()}</span><span className="min-w-0"><span className="block truncate text-xs font-semibold">{event.conflict_type || event.type || "衝突事件"}</span><span className="mt-0.5 block truncate text-[10px] text-muted-foreground">{timecode(event.critical_time_seconds)} · TTC {event.metrics?.TTC?.value ?? "—"}</span></span><span className={cn("rounded-full border px-1.5 py-0.5 text-[10px] font-semibold", SEVERITY_TONE[event.severity] || SEVERITY_TONE.low)}>{SEVERITY_LABEL[event.severity] || event.severity || "—"}</span></div>)}</div> : <PanelEmpty>尚無衝突事件</PanelEmpty>}
        </section>
      </div>
    </div>
    </>
  );
}

function OverviewState({ children, tone = "default" }) {
  return <div className={cn("flex h-[calc(100dvh-110px)] items-center justify-center rounded-xl border border-border bg-card text-sm text-muted-foreground", tone === "error" && "text-destructive")}>{children}</div>;
}

function PanelEmpty({ children }) {
  return <div className="flex h-full items-center justify-center text-xs text-muted-foreground">{children}</div>;
}

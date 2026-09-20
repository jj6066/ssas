import React, { useEffect, useRef, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, ClipboardCheck, Filter, Loader2, RotateCcw, SearchCheck, XCircle } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import ImageOverlayViewer from "@/components/ui/ImageOverlayViewer";
import PngExportButton from "@/components/ui/PngExportButton";
import { Textarea } from "@/components/ui/textarea";
import { useToast } from "@/components/ui/use-toast";
import { cn } from "@/lib/utils";
import { downloadCanvasAsPng, loadImageFromUrl } from "@/lib/pngExport";
import SynchronizedHlsPlayer from "./SynchronizedHlsPlayer";

const PAGE_SIZE = 6;
const METRIC_GROUPS = {
  time: { label: "時間裕度", codes: ["TTC", "TGAP"], description: "以時間衡量兩車距離風險；數值越小，反應餘裕越少。" },
  braking: { label: "制動需求", codes: ["DRAC", "MDRAC", "BR"], description: "衡量避免碰撞所需與實際的減速度；所需減速度越大，風險越高。" },
  space: { label: "空間間距", codes: ["SGAP"], description: "衡量兩車之間的實際空間距離；數值越小，車輛越接近。" },
};
const METRIC_NAMES = {
  TTC: "碰撞時間",
  TGAP: "時間間隔",
  DRAC: "避撞所需減速度",
  MDRAC: "修正避撞所需減速度",
  BR: "實際制動率",
  SGAP: "空間間距",
};
const METRIC_COLORS = { TTC: "#dc2626", TGAP: "#d97706", DRAC: "#e11d48", MDRAC: "#9333ea", BR: "#ea580c", SGAP: "#0891b2" };
const SEVERITY = {
  critical: { label: "極高", className: "border-red-300 bg-red-600/10 text-red-700", color: "#dc2626" },
  high: { label: "高", className: "border-orange-300 bg-orange-500/10 text-orange-700", color: "#f97316" },
  moderate: { label: "中", className: "border-amber-300 bg-amber-500/10 text-amber-700", color: "#f59e0b" },
};
const QA = {
  pending: { label: "待審查", className: "bg-slate-100 text-slate-600" },
  needs_review: { label: "需複核", className: "bg-amber-100 text-amber-800" },
  approved: { label: "已核准", className: "bg-emerald-100 text-emerald-700" },
  rejected: { label: "已排除", className: "bg-rose-100 text-rose-700" },
};

const fixed = (value, digits = 2) => Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : "—";
const formatTime = (seconds, precise = true) => {
  if (!Number.isFinite(Number(seconds))) return "—";
  const value = Math.max(0, Number(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const rawSeconds = precise ? (value % 60).toFixed(3).padStart(6, "0") : String(Math.floor(value % 60)).padStart(2, "0");
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${rawSeconds}`;
};
const shortId = (id) => id ? `CF-${String(id).slice(0, 8).toUpperCase()}` : "—";
const vehicleLabel = (value) => `V${String(value).padStart(4, "0")}`;
const encounterLabel = (value) => value === "lane_change" ? "變換車道型" : value === "rear_end" ? "追撞型" : value || "未分類";
const severityInfo = (value) => SEVERITY[value] || { label: value || "未分級", className: "border-border bg-muted text-muted-foreground", color: "#64748b" };
const qaInfo = (value) => QA[value] || { label: value || "未設定", className: "bg-muted text-muted-foreground" };

export default function ConflictAnalysis({ project, targetEvent }) {
  const [offset, setOffset] = useState(0);
  const [severity, setSeverity] = useState("");
  const [qaStatus, setQaStatus] = useState("");
  const [result, setResult] = useState({ data: null, loading: true, error: "" });
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState({ data: null, loading: false, error: "" });
  const [currentTime, setCurrentTime] = useState(0);
  const [seekTime, setSeekTime] = useState(null);
  const [metricGroup, setMetricGroup] = useState("time");
  const [selectedMetric, setSelectedMetric] = useState("TTC");
  const [mapMode, setMapMode] = useState("selected");
  const [refreshKey, setRefreshKey] = useState(0);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewNote, setReviewNote] = useState("");
  const [reviewSaving, setReviewSaving] = useState("");
  const [reviewError, setReviewError] = useState("");
  const { toast } = useToast();

  useEffect(() => {
    if (targetEvent?.id) setSelectedId(targetEvent.id);
  }, [targetEvent?.id, targetEvent?.requestId]);

  useEffect(() => {
    if (!project?.run) return;
    let active = true;
    setResult((value) => ({ ...value, loading: true, error: "" }));
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (severity) params.set("severity", severity);
    if (qaStatus) params.set("qa_status", qaStatus);
    api.request(`/api/runs/${project.run}/conflicts?${params}`).then((data) => {
      if (!active) return;
      setResult({ data, loading: false, error: "" });
      setSelectedId((current) => current && data.map_points.some((point) => point.id === current) ? current : data.items[0]?.id || null);
    }).catch((error) => active && setResult({ data: null, loading: false, error: error.message || "無法載入安全衝突" }));
    return () => { active = false; };
  }, [offset, project?.run, qaStatus, refreshKey, severity]);

  useEffect(() => {
    if (!project?.run || !selectedId) {
      setDetail({ data: null, loading: false, error: "" });
      return;
    }
    let active = true;
    setDetail({ data: null, loading: true, error: "" });
    api.request(`/api/runs/${project.run}/conflicts/${selectedId}`).then((data) => {
      if (!active) return;
      setDetail({ data, loading: false, error: "" });
      const start = Math.max(0, Number(data.event.begin_time_seconds || data.event.critical_time_seconds || 0) - 3);
      setSeekTime({ time: start, requestId: Date.now() });
      setCurrentTime(start);
      const availableCodes = Object.keys(data.event.metrics || {});
      if (!availableCodes.includes(selectedMetric)) setSelectedMetric(availableCodes[0] || "TTC");
    }).catch((error) => active && setDetail({ data: null, loading: false, error: error.message || "無法載入事件明細" }));
    return () => { active = false; };
    // selectedMetric intentionally follows the current event without refetching it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.run, refreshKey, selectedId]);

  if (!project?.run) return <FixedState message="這支影片尚未建立分析 Run。" />;
  const data = result.data;
  const analysis = data?.analysis;
  const summary = analysis?.summary || {};
  const conflictTotals = {
    candidate: data?.candidate_total ?? summary.candidate_total ?? summary.event_count,
    geometryValid: data?.geometry_valid_total ?? summary.geometry_valid_total,
    rejectedValid: data?.rejected_valid_total ?? summary.rejected_valid_total,
    effective: data?.effective_total ?? summary.effective_total,
  };
  const selectedEvent = detail.data?.event || data?.items.find((item) => item.id === selectedId) || null;
  const duration = Number(project.durationSeconds) || 0;
  const timelineEvents = (data?.map_points || []).map((event) => ({
    ...event,
    progress: duration > 0 ? Math.max(0, Math.min(100, Number(event.critical_time_seconds) / duration * 100)) : 0,
    time: formatTime(event.critical_time_seconds),
  }));
  const highlights = buildHighlights(detail.data?.participant_samples, currentTime);

  const openReview = () => {
    setReviewNote("");
    setReviewError("");
    setReviewOpen(true);
  };

  const submitReview = async (nextStatus) => {
    if (!selectedId || !project.run || reviewSaving) return;
    setReviewSaving(nextStatus);
    setReviewError("");
    try {
      const response = await api.request(`/api/runs/${project.run}/conflicts/${selectedId}/qa`, {
        method: "PATCH",
        body: JSON.stringify({ qa_status: nextStatus, note: reviewNote.trim() || null }),
      });
      setResult((current) => current.data ? {
        ...current,
        data: {
          ...current.data,
          items: current.data.items.map((event) => event.id === selectedId ? { ...event, qa_status: response.qa_status } : event),
          map_points: current.data.map_points.map((event) => event.id === selectedId ? { ...event, qa_status: response.qa_status } : event),
        },
      } : current);
      setDetail((current) => current.data?.event?.id === selectedId ? {
        ...current,
        data: {
          ...current.data,
          event: { ...current.data.event, qa_status: response.qa_status },
          qa_reviews: [response.review, ...(current.data.qa_reviews || [])],
        },
      } : current);
      setReviewOpen(false);
      setReviewNote("");
      toast({
        title: `已將 ${shortId(selectedId)} 標記為${qaInfo(response.qa_status).label}`,
        description: "審查人、時間、備註與前後狀態已保存。",
      });
      setRefreshKey((value) => value + 1);
    } catch (error) {
      const message = error.message || "無法保存人工審查結果";
      setReviewError(message);
      toast({ title: "審查結果未保存", description: message, variant: "destructive" });
    } finally {
      setReviewSaving("");
    }
  };

  return (
    <><div className="flex h-[calc(100dvh-110px)] flex-col gap-3 overflow-hidden">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 rounded-xl border border-border bg-card px-3 shadow-soft">
        <div className="flex min-w-0 items-center gap-3">
          <div className="shrink-0">
            <div className="flex items-center gap-2"><h3 className="font-display text-base font-bold">安全衝突</h3>{analysis && <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">v{analysis.version}</span>}</div>
            <p className="text-[10px] text-muted-foreground">路段事件檢視與影像 QA</p>
          </div>
          <div className="hidden h-7 w-px bg-border xl:block" />
          <div className="hidden items-center gap-1.5 xl:flex">
            <SummaryBadge label="TTC 候選" value={conflictTotals.candidate} title="TTC 小於或等於門檻的原始候選事件，包含已排除事件。" />
            <SummaryBadge label="幾何通過" value={conflictTotals.geometryValid} tone="amber" title="兩條觀測軌跡在設定容許距離內到達同一位置的候選事件。" />
            <SummaryBadge label="人工排除" value={conflictTotals.rejectedValid} tone="red" title="幾何通過、但經人工判定排除的事件。" />
            <SummaryBadge label="最終有效" value={conflictTotals.effective} tone="green" title="幾何通過數扣除人工排除數。" />
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Filter className="h-3.5 w-3.5 text-muted-foreground" />
          <select value={severity} onChange={(event) => { setSeverity(event.target.value); setOffset(0); }} aria-label="嚴重度篩選" className="h-8 rounded-lg border border-border bg-background px-2 text-xs">
            <option value="">全部嚴重度</option><option value="critical">極高</option><option value="high">高</option><option value="moderate">中</option>
          </select>
          <select value={qaStatus} onChange={(event) => { setQaStatus(event.target.value); setOffset(0); }} aria-label="QA 狀態篩選" className="h-8 rounded-lg border border-border bg-background px-2 text-xs">
            <option value="">全部 QA</option><option value="needs_review">需複核</option><option value="pending">待審查</option><option value="approved">已核准</option><option value="rejected">已排除</option>
          </select>
          {(severity || qaStatus) && <button type="button" onClick={() => { setSeverity(""); setQaStatus(""); setOffset(0); }} className="rounded-lg border border-border p-2 text-muted-foreground hover:bg-muted" aria-label="清除篩選" title="清除篩選"><RotateCcw className="h-3.5 w-3.5" /></button>}
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-rows-[minmax(280px,1.15fr)_minmax(220px,.85fr)] gap-3">
        <section className="grid min-h-0 gap-3 lg:grid-cols-[minmax(0,1.65fr)_minmax(300px,.72fr)]">
          <SynchronizedHlsPlayer leftUrl={project.streams?.tracking || []} leftTitle={selectedEvent ? `衝突影像 · ${shortId(selectedEvent.id)}` : "衝突影像"} compact highlights={highlights} sourceWidth={project.width || 1920} sourceHeight={project.height || 1080} frameRate={project.fps} events={timelineEvents} selectedId={selectedId} onSelectEvent={setSelectedId} seekToSeconds={seekTime} onTimeChange={setCurrentTime} />
          <BirdEyePanel backgroundUrl={project.aerialmapUrl} bounds={analysis?.coordinate_bounds} points={data?.map_points || []} selectedId={selectedId} onSelect={setSelectedId} participantSamples={detail.data?.participant_samples} currentTime={currentTime} mode={mapMode} onModeChange={setMapMode} />
        </section>

        <section className="grid min-h-0 gap-3 lg:grid-cols-[minmax(0,1.65fr)_minmax(300px,.72fr)]">
          <EventTable data={data} loading={result.loading} error={result.error} selectedId={selectedId} onSelect={setSelectedId} offset={offset} onOffsetChange={setOffset} />
          <EventInspector detail={detail} event={selectedEvent} currentTime={currentTime} onSeek={(time) => { setSeekTime({ time, requestId: Date.now() }); setCurrentTime(time); }} metricGroup={metricGroup} onMetricGroupChange={(group) => { setMetricGroup(group); setSelectedMetric(METRIC_GROUPS[group].codes[0]); }} selectedMetric={selectedMetric} onMetricChange={setSelectedMetric} onReview={openReview} />
        </section>
      </div>
    </div>
    <QaReviewDialog
      open={reviewOpen}
      onOpenChange={setReviewOpen}
      event={selectedEvent}
      note={reviewNote}
      onNoteChange={setReviewNote}
      saving={reviewSaving}
      error={reviewError}
      reviews={detail.data?.qa_reviews || []}
      onSubmit={submitReview}
    /></>
  );
}

function SummaryBadge({ label, value, tone, title }) {
  return <span title={title} className={cn("rounded-md bg-secondary px-2 py-1 text-[10px] text-muted-foreground", tone === "red" && "bg-red-50 text-red-700", tone === "orange" && "bg-orange-50 text-orange-700", tone === "amber" && "bg-amber-50 text-amber-700", tone === "green" && "bg-emerald-50 text-emerald-700")}><strong className="mr-1 font-mono text-xs text-foreground">{value ?? 0}</strong>{label}</span>;
}

function EventTable({ data, loading, error, selectedId, onSelect, offset, onOffsetChange }) {
  const total = data?.total || 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-10 shrink-0 items-center justify-between border-b border-border px-3"><div><span className="text-xs font-bold">TTC 候選事件</span><span className="ml-2 text-[10px] text-muted-foreground">{total} 件符合條件</span></div><span className="font-mono text-[10px] text-muted-foreground">{page} / {pages}</span></div>
    <div className="min-h-0 flex-1">
      {loading && <TableState>載入事件中…</TableState>}
      {error && <TableState error>{error}</TableState>}
      {!loading && !error && !data?.items.length && <TableState>目前篩選條件沒有事件</TableState>}
      {!loading && !error && data?.items.length > 0 && <table className="w-full table-fixed text-[11px]">
        <thead className="bg-secondary/55 text-muted-foreground"><tr>{[["事件", "w-[16%]"], ["臨界時間", "w-[16%]"], ["類型", "w-[15%]"], ["車輛", "w-[20%]"], ["TTC", "w-[10%]"], ["風險", "w-[10%]"], ["QA", "w-[13%]"]].map(([label, width]) => <th key={label} className={cn("h-8 px-2 text-left font-medium", width)}>{label}</th>)}</tr></thead>
        <tbody>{data.items.map((event) => {
          const participants = event.participants || [];
          const eventSeverity = severityInfo(event.severity);
          const eventQa = qaInfo(event.qa_status);
          return <tr key={event.id} onClick={() => onSelect(event.id)} className={cn("h-9 cursor-pointer border-t border-border hover:bg-muted/45", selectedId === event.id && "bg-accent/10 ring-1 ring-inset ring-accent/30")}>
            <td className="truncate px-2 font-mono font-bold text-accent">{shortId(event.id)}</td><td className="truncate px-2 font-mono">{formatTime(event.critical_time_seconds)}</td><td className="truncate px-2">{encounterLabel(event.encounter_type)}</td><td className="truncate px-2">{participants.map((item) => vehicleLabel(item.vehicle_id)).join(" / ") || "—"}</td><td className="truncate px-2 font-mono">{formatMetric(event.metrics?.TTC)}</td><td className="px-2"><span className={cn("rounded-full border px-1.5 py-0.5 text-[9px] font-semibold", eventSeverity.className)}>{eventSeverity.label}</span></td><td className="px-2"><span className={cn("rounded-full px-1.5 py-0.5 text-[9px] font-semibold", eventQa.className)}>{eventQa.label}</span></td>
          </tr>;
        })}</tbody>
      </table>}
    </div>
    <div className="flex h-9 shrink-0 items-center justify-between border-t border-border px-2 text-[10px]"><div className="flex gap-1"><PageButton disabled={offset === 0} onClick={() => onOffsetChange(0)}>第一頁</PageButton><PageButton disabled={offset === 0} onClick={() => onOffsetChange(Math.max(0, offset - PAGE_SIZE))}>上一頁</PageButton></div><div className="flex gap-1"><PageButton disabled={offset + PAGE_SIZE >= total} onClick={() => onOffsetChange(offset + PAGE_SIZE)}>下一頁</PageButton><PageButton disabled={offset + PAGE_SIZE >= total} onClick={() => onOffsetChange(Math.max(0, (pages - 1) * PAGE_SIZE))}>最後頁</PageButton></div></div>
  </div>;
}

function EventInspector({ detail, event, currentTime, onSeek, metricGroup, onMetricGroupChange, selectedMetric, onMetricChange, onReview }) {
  const chartRef = useRef(null);
  if (!event) return <FixedState message={detail.error || "請選擇一筆衝突事件"} compact />;
  const eventSeverity = severityInfo(event.severity);
  const eventQa = qaInfo(event.qa_status);
  const group = METRIC_GROUPS[metricGroup];
  const samples = detail.data?.metric_samples?.[selectedMetric] || [];
  const metric = event.metrics?.[selectedMetric];
  const participants = event.participants || [];
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border px-3"><div className="min-w-0"><div className="flex items-center gap-1.5"><span className="font-mono text-xs font-bold text-accent">{shortId(event.id)}</span><span className={cn("rounded-full border px-1.5 py-0.5 text-[9px] font-semibold", eventSeverity.className)}>{eventSeverity.label}</span><span className={cn("rounded-full px-1.5 py-0.5 text-[9px] font-semibold", eventQa.className)}>{eventQa.label}</span></div><p className="truncate text-[10px] text-muted-foreground">{encounterLabel(event.encounter_type)} · {participants.map((item) => `${item.role} ${vehicleLabel(item.vehicle_id)}`).join(" / ")}</p></div><div className="flex shrink-0 items-center gap-1"><button type="button" onClick={() => onSeek(Math.max(0, Number(event.begin_time_seconds) - 3))} className="rounded-md border border-border px-2 py-1 text-[10px] font-semibold hover:bg-muted">跳至事件</button><button type="button" onClick={onReview} disabled={detail.loading} className="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-[10px] font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"><ClipboardCheck className="h-3 w-3" />人工審查</button></div></div>
    <div className="flex h-9 shrink-0 items-center gap-1 border-b border-border px-2">{Object.entries(METRIC_GROUPS).map(([key, item]) => <button key={key} type="button" title={item.description} aria-label={`${item.label}：${item.description}`} onClick={() => onMetricGroupChange(key)} className={cn("rounded px-2 py-1 text-[10px] font-medium", metricGroup === key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}>{item.label}</button>)}</div>
    <div className="grid shrink-0 gap-1.5 p-2" style={{ gridTemplateColumns: `repeat(${group.codes.length}, minmax(0,1fr))` }}>{group.codes.map((code) => <button key={code} type="button" onClick={() => onMetricChange(code)} className={cn("min-w-0 rounded-lg border px-2 py-1.5 text-left", selectedMetric === code ? "border-accent bg-accent/8" : "border-border hover:bg-muted/40")}><span className="block text-[9px] text-muted-foreground">{code} · {METRIC_NAMES[code]}</span><strong className="mt-0.5 block truncate font-mono text-xs">{formatMetric(event.metrics?.[code])}</strong></button>)}</div>
    <div ref={chartRef} className="min-h-0 flex-1 border-t border-border px-2 pb-1 pt-1"><div className="flex h-6 items-center justify-between"><span className="text-[10px] font-semibold">{selectedMetric} · 事件期間</span><div className="flex items-center gap-2"><span className="font-mono text-[9px] text-muted-foreground">{formatTime(currentTime)}</span><PngExportButton targetRef={chartRef} filename={`${shortId(event.id)}-${selectedMetric}`} /></div></div>
      {detail.loading && <div className="flex h-[calc(100%-24px)] items-center justify-center text-xs text-muted-foreground">載入逐幀資料…</div>}{detail.error && <div className="flex h-[calc(100%-24px)] items-center justify-center text-xs text-red-700">{detail.error}</div>}{!detail.loading && !detail.error && samples.length === 0 && <div className="flex h-[calc(100%-24px)] items-center justify-center text-xs text-muted-foreground">此指標沒有逐幀序列</div>}{!detail.loading && !detail.error && samples.length > 0 && <div className="h-[calc(100%-24px)] min-h-[82px]"><ResponsiveContainer width="100%" height="100%"><LineChart data={samples} onClick={(state) => Number.isFinite(state?.activeLabel) && onSeek(Number(state.activeLabel))}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="time_seconds" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(value) => formatTime(value, false)} tick={{ fontSize: 8 }} axisLine={false} tickLine={false} /><YAxis width={42} tick={{ fontSize: 8 }} axisLine={false} tickLine={false} unit={metric?.unit ? ` ${metric.unit}` : ""} /><Tooltip labelFormatter={(value) => `影片時間 ${formatTime(value)}`} formatter={(value) => [fixed(value, 3), `${selectedMetric} (${metric?.unit || ""})`]} /><ReferenceLine x={currentTime} stroke="#dc2626" strokeWidth={1.2} /><Line type="monotone" dataKey="value" name={selectedMetric} stroke={METRIC_COLORS[selectedMetric]} strokeWidth={1.8} dot={false} connectNulls={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div>}
    </div>
    <div className="flex h-7 shrink-0 items-center gap-3 border-t border-border px-3 text-[9px] text-muted-foreground"><span>臨界 {formatTime(event.critical_time_seconds)}</span><span>Frame {event.critical_frame ?? "—"}</span><span className="truncate">車道 {(event.lane_ids || []).join("、") || "—"}</span><span className={cn("truncate", event.conflict_point?.valid ? "text-emerald-700" : "text-amber-700")}>{event.conflict_point?.valid ? `衝突點已驗證 · 路徑差 ${fixed(event.conflict_point.path_separation_m, 3)} m` : "兩軌跡未通過同一點"}</span><span className="ml-auto truncate">位置 {formatPosition(event.position)}</span></div>
  </div>;
}

function QaReviewDialog({ open, onOpenChange, event, note, onNoteChange, saving, error, reviews, onSubmit }) {
  const currentQa = qaInfo(event?.qa_status);
  return <Dialog open={open} onOpenChange={(value) => !saving && onOpenChange(value)}>
    <DialogContent className="max-w-xl">
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2"><ClipboardCheck className="h-5 w-5 text-primary" />人工審查 {shortId(event?.id)}</DialogTitle>
        <DialogDescription>目前狀態：<span className={cn("rounded-full px-1.5 py-0.5 font-semibold", currentQa.className)}>{currentQa.label}</span>。審查結果可再次變更，系統會保留每次決定。</DialogDescription>
      </DialogHeader>
      <div className="space-y-3">
        <label className="block text-xs font-semibold">審查備註（選填）
          <Textarea value={note} onChange={(changeEvent) => onNoteChange(changeEvent.target.value)} maxLength={1000} rows={4} disabled={Boolean(saving)} className="mt-1 font-normal" placeholder="記錄影像、軌跡、車輛 ID 或誤差判斷依據…" />
        </label>
        <div className="text-right text-[10px] text-muted-foreground">{note.length} / 1000</div>
        {error && <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{error}</div>}
        <ReviewHistory reviews={reviews} />
      </div>
      <DialogFooter className="gap-2 sm:space-x-0">
        <Button type="button" variant="outline" onClick={() => onSubmit("needs_review")} disabled={Boolean(saving)}>{saving === "needs_review" ? <Loader2 className="animate-spin" /> : <SearchCheck />}需複核</Button>
        <Button type="button" variant="destructive" onClick={() => onSubmit("rejected")} disabled={Boolean(saving)}>{saving === "rejected" ? <Loader2 className="animate-spin" /> : <XCircle />}排除</Button>
        <Button type="button" onClick={() => onSubmit("approved")} disabled={Boolean(saving)}>{saving === "approved" ? <Loader2 className="animate-spin" /> : <CheckCircle2 />}核准</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}

function ReviewHistory({ reviews }) {
  if (!reviews.length) return <div className="rounded-lg border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">尚無人工審查紀錄。</div>;
  return <div className="max-h-32 space-y-2 overflow-y-auto rounded-lg border border-border p-3"><div className="text-xs font-semibold">審查紀錄</div>{reviews.map((review) => {
    const status = review.details?.qa_status;
    const reviewer = review.reviewer_name || "使用者";
    const reviewedAt = review.reviewed_at ? new Date(review.reviewed_at).toLocaleString("zh-TW", { hour12: false }) : "—";
    return <div key={review.decision_id} className="border-t border-border pt-2 text-[11px]"><div className="flex items-center justify-between gap-2"><span className={cn("rounded-full px-1.5 py-0.5 font-semibold", qaInfo(status).className)}>{qaInfo(status).label}</span><span className="text-muted-foreground">{reviewer} · {reviewedAt}</span></div>{review.reason && <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{review.reason}</p>}</div>;
  })}</div>;
}

function BirdEyePanel({ backgroundUrl, bounds, points, selectedId, onSelect, participantSamples, currentTime, mode, onModeChange }) {
  const width = Math.max(Number(bounds?.max_x) - Number(bounds?.min_x || 0), 1);
  const height = Math.max(Number(bounds?.max_y) - Number(bounds?.min_y || 0), 1);
  const minX = Number(bounds?.min_x || 0);
  const minY = Number(bounds?.min_y || 0);
  const renderView = { minX, minY, width, height };
  const toRenderPoint = (x, y) => ({ x: Number(x), y: Number(y) });
  const markerRadius = { selected: 0.75, regular: 0.42, current: 0.72, labelOffset: 0.6, labelSize: 0.8 };
  const validPoints = points.filter((point) => Number.isFinite(point.aerial_x) && Number.isFinite(point.aerial_y) && point.conflict_point?.valid);
  const selectedPoint = validPoints.find((point) => point.id === selectedId);
  const visiblePoints = mode === "selected" ? (selectedPoint ? [selectedPoint] : []) : validPoints;
  const tracks = Object.values(participantSamples || {});
  const exportComposite = async () => {
    const image = backgroundUrl ? await loadImageFromUrl(backgroundUrl) : null;
    const canvas = document.createElement("canvas");
    canvas.width = image?.naturalWidth || 912;
    canvas.height = image?.naturalHeight || 2520;
    const context = canvas.getContext("2d");
    if (image) context.drawImage(image, 0, 0, canvas.width, canvas.height);
    else {
      context.fillStyle = "#0f172a";
      context.fillRect(0, 0, canvas.width, canvas.height);
    }
    const toCanvas = (x, y) => {
      const point = toRenderPoint(x, y);
      return {
        x: (point.x - renderView.minX) / renderView.width * canvas.width,
        y: (point.y - renderView.minY) / renderView.height * canvas.height,
      };
    };
    visiblePoints.forEach((point) => {
      const mapped = toCanvas(point.aerial_x, point.aerial_y);
      context.beginPath();
      context.arc(mapped.x, mapped.y, point.id === selectedId ? 12 : 6, 0, Math.PI * 2);
      context.fillStyle = severityInfo(point.severity).color;
      context.fill();
      context.strokeStyle = "white";
      context.lineWidth = 2;
      context.stroke();
    });
    tracks.forEach((samples, index) => {
      const clean = samples.filter((sample) => Number.isFinite(sample.x) && Number.isFinite(sample.y));
      if (!clean.length) return;
      context.beginPath();
      clean.forEach((sample, sampleIndex) => {
        const point = toCanvas(sample.x, sample.y);
        if (sampleIndex) context.lineTo(point.x, point.y);
        else context.moveTo(point.x, point.y);
      });
      context.strokeStyle = index === 0 ? "#22d3ee" : "#fbbf24";
      context.lineWidth = 5;
      context.stroke();
    });
    await downloadCanvasAsPng(canvas, `conflicts-aerial-${mode}`);
  };
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-9 shrink-0 items-center justify-between gap-1 border-b border-border bg-slate-950 px-2 text-white"><div className="min-w-0 truncate"><span className="text-xs font-semibold">鳥瞰衝突圖</span><span className="ml-1.5 text-[9px] text-white/45">{visiblePoints.length} 點</span></div><div className="flex shrink-0 rounded bg-white/10 p-0.5"><button type="button" onClick={() => onModeChange("all")} className={cn("rounded px-1.5 py-1 text-[9px]", mode === "all" && "bg-white text-slate-900")}>全部</button><button type="button" onClick={() => onModeChange("selected")} className={cn("rounded px-1.5 py-1 text-[9px]", mode === "selected" && "bg-white text-slate-900")}>選中</button></div></div>
    <div className="min-h-0 flex-1 p-2"><ImageOverlayViewer backgroundUrl={backgroundUrl} viewBox={renderView} ariaLabel="航空影像安全衝突圖" filename={`conflicts-aerial-${mode}`} onExport={exportComposite}>
      {mode === "selected" && tracks.map((samples, index) => {
        const path = samples.filter((sample) => Number.isFinite(sample.x) && Number.isFinite(sample.y)).map((sample) => { const point = toRenderPoint(sample.x, sample.y); return `${point.x},${point.y}`; }).join(" ");
        return path && <polyline key={index} points={path} fill="none" stroke={index === 0 ? "#22d3ee" : "#fbbf24"} strokeWidth="3" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />;
      })}
      {visiblePoints.map((point) => { const rendered = toRenderPoint(point.aerial_x, point.aerial_y); return <g key={point.id} data-overlay-interactive="true" onClick={() => onSelect(point.id)} className="cursor-pointer"><circle cx={rendered.x} cy={rendered.y} r={point.id === selectedId ? markerRadius.selected : markerRadius.regular} fill={severityInfo(point.severity).color} stroke="white" strokeWidth="0.14" vectorEffect="non-scaling-stroke" /><title>{shortId(point.id)} · {formatTime(point.critical_time_seconds)}</title></g>; })}
      {mode === "selected" && tracks.map((samples, index) => { const current = nearestSample(samples, currentTime); if (!current || !Number.isFinite(current.x) || !Number.isFinite(current.y)) return null; const rendered = toRenderPoint(current.x, current.y); return <g key={`current-${index}`}><circle cx={rendered.x} cy={rendered.y} r={markerRadius.current} fill={index === 0 ? "#22d3ee" : "#fbbf24"} stroke="white" strokeWidth="0.15" /><text x={rendered.x + markerRadius.labelOffset} y={rendered.y - markerRadius.labelOffset} fontSize={markerRadius.labelSize} fill="white" stroke="#0f172a" strokeWidth="0.06">{vehicleLabel(current.vehicle_id)}</text></g>; })}
    </ImageOverlayViewer></div>
  </div>;
}

function buildHighlights(participantSamples, currentTime) {
  return Object.values(participantSamples || {}).map((samples, index) => { const sample = nearestSample(samples.filter((item) => [item.bbox_x1, item.bbox_y1, item.bbox_x2, item.bbox_y2].every(Number.isFinite)), currentTime); return sample ? { ...sample, label: vehicleLabel(sample.vehicle_id), color: index === 0 ? "#22d3ee" : "#fbbf24" } : null; }).filter(Boolean);
}
function nearestSample(samples, currentTime) { if (!samples?.length) return null; return samples.reduce((nearest, sample) => Math.abs(Number(sample.time_seconds) - currentTime) < Math.abs(Number(nearest.time_seconds) - currentTime) ? sample : nearest, samples[0]); }
function formatMetric(metric) { if (!metric || !Number.isFinite(Number(metric.value))) return "—"; const magnitude = Math.abs(Number(metric.value)); const digits = magnitude >= 100 ? 1 : magnitude >= 10 ? 2 : 3; return `${fixed(metric.value, digits)}${metric.unit ? ` ${metric.unit}` : ""}`; }
function formatPosition(position) { const geo = position?.geographic; if (Number.isFinite(Number(geo?.lat)) && Number.isFinite(Number(geo?.lon))) return `${Number(geo.lat).toFixed(6)}, ${Number(geo.lon).toFixed(6)}`; const aerial = position?.aerial; if (Number.isFinite(Number(aerial?.x)) && Number.isFinite(Number(aerial?.y))) return `X ${fixed(aerial.x, 2)} / Y ${fixed(aerial.y, 2)} m`; return "—"; }
function PageButton({ disabled, onClick, children }) { return <button type="button" disabled={disabled} onClick={onClick} className="rounded px-2 py-1 hover:bg-muted disabled:opacity-30">{children}</button>; }
function TableState({ children, error }) { return <div className={cn("flex h-full items-center justify-center p-6 text-sm text-muted-foreground", error && "text-red-700")}>{children}</div>; }
function FixedState({ message, compact = false }) { return <div className={cn("flex items-center justify-center rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground", compact ? "h-full" : "h-[calc(100dvh-110px)]")}>{message}</div>; }

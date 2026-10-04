import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity, AlertTriangle, BarChart3, CarFront, CheckCircle2, Clock3, Crosshair,
  Database, Gauge, Loader2, Route, Timer, TrafficCone,
} from "lucide-react";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, Line, LineChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "@/api/client";
import PngExportButton from "@/components/ui/PngExportButton";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import TrafficGeometryEditor from "./TrafficGeometryEditor";

const TABS = [
  { key: "overview", label: "交通總覽", icon: BarChart3 },
  { key: "flow", label: "流量與車種", icon: CarFront },
  { key: "speed", label: "速度與加速度", icon: Gauge },
  { key: "travel", label: "旅行時間與延誤", icon: Timer },
];

const CLASS_LABELS = { car: "小客車", motorcycle: "機車", bus: "公車", truck: "大型車" };
const CLASS_ID_LABELS = { 2: "小客車", 3: "機車", 5: "公車", 7: "大型車" };
const number = (value, digits = 0) => Number.isFinite(Number(value))
  ? new Intl.NumberFormat("zh-TW", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(Number(value))
  : "—";
const kmh = (value) => Number.isFinite(Number(value)) ? Number(value) * 3.6 : null;
const percent = (value) => Number.isFinite(Number(value)) ? `${number(Number(value) * 100, 1)}%` : "—";
const seconds = (value) => Number.isFinite(Number(value)) ? `${number(value, 1)} 秒` : "—";
const duration = (value) => {
  if (!Number.isFinite(Number(value))) return "—";
  const total = Math.max(0, Number(value));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = Math.floor(total % 60);
  return hours ? `${hours} 小時 ${minutes} 分` : minutes ? `${minutes} 分 ${secs} 秒` : `${secs} 秒`;
};
const timeLabel = (value) => {
  if (!Number.isFinite(Number(value))) return "—";
  const total = Math.max(0, Number(value));
  return `${String(Math.floor(total / 3600)).padStart(2, "0")}:${String(Math.floor((total % 3600) / 60)).padStart(2, "0")}:${String(Math.floor(total % 60)).padStart(2, "0")}`;
};

function Card({ icon: Icon, label, value, detail = "", tone = "accent", compact = false, onClick = null }) {
  const toneClass = {
    accent: "bg-accent/10 text-accent", primary: "bg-primary/10 text-primary",
    amber: "bg-amber-500/10 text-amber-700", emerald: "bg-emerald-500/10 text-emerald-700",
  }[tone];
  const Component = onClick ? "button" : "article";
  return <Component type={onClick ? "button" : undefined} onClick={onClick || undefined} className={cn("rounded-xl border border-border bg-card text-left shadow-soft", compact ? "p-3" : "p-4", onClick && "w-full cursor-pointer transition-colors hover:border-accent/50 hover:bg-accent/[0.03] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}>
    <div className={cn("flex items-center justify-center rounded-lg", compact ? "h-7 w-7" : "h-9 w-9", toneClass)}><Icon className="h-4 w-4" /></div>
    <p className={cn("font-display font-bold tabular-nums", compact ? "mt-2 text-xl" : "mt-3 text-2xl")}>{value}</p>
    <p className="mt-1 text-xs font-medium text-muted-foreground">{label}</p>
    {detail && <p className={cn("text-[11px] leading-4 text-muted-foreground", compact ? "mt-1" : "mt-2")}>{detail}</p>}
  </Component>;
}

function Panel({ title, description, children, className = "", exportName = "" }) {
  const panelRef = useRef(null);
  return <section ref={panelRef} className={cn("rounded-xl border border-border bg-card p-5 shadow-soft", className)}>
    <div className="flex items-start justify-between gap-3"><div><h4 className="font-display text-base font-bold">{title}</h4>{description && <p className="mt-1 text-xs leading-5 text-muted-foreground">{description}</p>}</div>{exportName && <PngExportButton targetRef={panelRef} filename={exportName} />}</div>
    <div className="mt-5">{children}</div>
  </section>;
}

function Availability({ available, title, children, applicable = true }) {
  return <div className={cn(
    "flex gap-3 rounded-xl border p-4 text-sm",
    available ? "border-emerald-200 bg-emerald-50/70 text-emerald-900" : applicable ? "border-amber-200 bg-amber-50/70 text-amber-900" : "border-border bg-muted/35 text-muted-foreground"
  )}>
    {available ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : applicable ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> : <TrafficCone className="mt-0.5 h-4 w-4 shrink-0" />}
    <div><p className="font-semibold">{title}</p>{children && <p className="mt-1 text-xs leading-5 opacity-85">{children}</p>}</div>
  </div>;
}

function EmptyResult({ project, error = "", loading = false, onConfigure = () => {} }) {
  return <div className="rounded-xl border border-border bg-card px-6 py-16 text-center shadow-soft">
    {loading ? <Loader2 className="mx-auto h-8 w-8 animate-spin text-accent" /> : <Database className="mx-auto h-9 w-9 text-muted-foreground/40" />}
    <h3 className="mt-4 font-display text-lg font-bold">{loading ? "載入交通運行彙總" : "尚未建立交通運行彙總"}</h3>
    <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-muted-foreground">{loading ? "正在讀取這次 Processing Run 的 PostgreSQL 分析結果。" : error || (project?.run ? "此 Run 已有軌跡與運動學資料，但尚未執行交通彙總程序。" : "這個專案尚未綁定可分析的 Processing Run。")}</p>
    {!loading && project?.calibrationId && <button type="button" onClick={onConfigure} className="mt-5 inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground hover:bg-primary/90"><Crosshair className="h-4 w-4" /> 設定鳥瞰幾何</button>}
  </div>;
}

export default function TrafficAnalysis({ project, site }) {
  const [tab, setTab] = useState("overview");
  const [bucket, setBucket] = useState(300);
  const [geometryOpen, setGeometryOpen] = useState(false);
  const [state, setState] = useState({ loading: true, data: null, error: "" });

  useEffect(() => {
    let active = true;
    if (!project?.run) {
      setState({ loading: false, data: null, error: "尚無可用的 Processing Run。" });
      return () => { active = false; };
    }
    setState((current) => ({ ...current, loading: true, error: "" }));
    api.request(`/api/runs/${project.run}/traffic-analysis?bucket_seconds=${bucket}`)
      .then((data) => { if (active) setState({ loading: false, data, error: "" }); })
      .catch((error) => { if (active) setState({ loading: false, data: null, error: error.message || "無法載入交通運行分析" }); });
    return () => { active = false; };
  }, [bucket, project?.run]);

  if (state.loading && !state.data) return <EmptyResult project={project} loading />;
  if (!state.data) return <><EmptyResult project={project} error={state.error} onConfigure={() => setGeometryOpen(true)} /><TrafficGeometryEditor open={geometryOpen} onOpenChange={setGeometryOpen} project={project} site={site} /></>;
  const summary = state.data.analysis.summary;
  const availability = state.data.analysis.availability;
  const intervalLabel = bucket === 60 ? "1 分鐘" : bucket === 300 ? "5 分鐘" : "15 分鐘";

  return <div className="space-y-3">
    <nav aria-label="交通運行分析" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-card p-1.5 shadow-soft">
      <div role="tablist" aria-label="交通運行分析分頁" className="flex gap-1 overflow-x-auto">{TABS.map((item) => { const Icon = item.icon; return <button key={item.key} type="button" role="tab" aria-selected={tab === item.key} onClick={() => setTab(item.key)} className={cn("flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors", tab === item.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground")}><Icon className="h-4 w-4" /> {item.label}</button>; })}</div>
      <div className="flex items-center gap-2 pr-1">
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">趨勢彙整<select value={bucket} onChange={(event) => setBucket(Number(event.target.value))} className="h-8 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus:ring-2 focus:ring-ring"><option value={60}>1 分鐘</option><option value={300}>5 分鐘</option><option value={900}>15 分鐘</option></select></label>
        <button type="button" onClick={() => setGeometryOpen(true)} className="flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-background hover:bg-muted" aria-label="鳥瞰幾何設定" title="鳥瞰幾何設定"><Crosshair className="h-4 w-4 text-accent" /></button>
      </div>
    </nav>

    {tab === "overview" && <OverviewTab summary={summary} availability={availability} intervals={state.data.intervals} intervalLabel={intervalLabel} eventDetails={state.data.event_details} />}
    {tab === "flow" && <FlowTab summary={summary} intervals={state.data.intervals} classIntervals={state.data.class_intervals} />}
    {tab === "speed" && <SpeedTab summary={summary} cells={state.data.spatial_cells} eventDetails={state.data.event_details} />}
    {tab === "travel" && <TravelTab summary={summary} availability={availability} />}
    <TrafficGeometryEditor open={geometryOpen} onOpenChange={setGeometryOpen} project={project} site={site} />
  </div>;
}

function OverviewTab({ summary, availability, intervals, intervalLabel, eventDetails = {} }) {
  const [eventType, setEventType] = useState(null);
  const speed = summary.speed_mps || {};
  const travelSpeed = summary.travel_speed_mps || {};
  const braking = summary.hard_braking || {
    event_count: summary.events?.hard_braking,
    base_threshold_mps2: summary.events?.hard_braking_threshold_mps2,
  };
  const accelerating = summary.hard_acceleration || {
    event_count: summary.events?.hard_acceleration,
    base_threshold_mps2: summary.events?.hard_acceleration_threshold_mps2,
  };
  const selectedEventSummary = eventType === "hard_braking" ? braking : accelerating;
  return <div className="space-y-3">
    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
      <Card compact icon={CarFront} label="有效交通量" value={availability.effective_volume ? number(summary.volume?.effective_count) : "尚未計算"} detail={availability.effective_volume ? "合併軌跡且縱向進度達路長 1/4" : "需先重算有效軌跡指標"} tone={availability.effective_volume ? "emerald" : "amber"} />
      <Card compact icon={Route} label="觀測軌跡" value={`${number(summary.volume?.track_count)} 條`} detail={`觀測長度 ${duration(summary.observation?.duration_seconds)}`} />
      <Card compact icon={Gauge} label="運行空間平均速度" value={`${number(kmh(speed.mean), 1)} km/h`} detail={`扣除停止；有效軌跡平均觀測速度 ${number(kmh(travelSpeed.mean), 1)} km/h`} tone="primary" />
      <Card compact icon={Activity} label="急加速候選事件" value={`${number(accelerating.event_count)} 件`} detail={`≥ ${number(accelerating.base_threshold_mps2, 1)} m/s² · 點擊查看`} tone="amber" onClick={() => setEventType("hard_acceleration")} />
      <Card compact icon={Activity} label="急減速候選事件" value={`${number(braking.event_count)} 件`} detail={`≤ ${number(braking.base_threshold_mps2, 1)} m/s² · 點擊查看`} tone="amber" onClick={() => setEventType("hard_braking")} />
    </div>
    <div className="grid gap-3 xl:grid-cols-[1.35fr_.65fr]">
      <Panel title="全時段交通趨勢" description={`每 ${intervalLabel}統計交通量與平均速度。`} exportName="traffic-overview-trend"><IntervalChart intervals={intervals} formal={availability.formal_volume} /></Panel>
      <Panel title="分析可用性" description="有效軌跡指標採同一個合格軌跡母體；自由流延誤需要明確基準。"><div className="space-y-2.5"><StatusRow label="有效交通量" ready={availability.effective_volume} /><StatusRow label="有效軌跡旅行時間" ready={availability.travel_time} /><StatusRow label="平均延誤" ready={availability.delay} /><StatusRow label="距離正規化速度熱圖" ready={availability.spatial_heatmap} /><StatusRow label="排隊分析" ready={false} value={availability.queue_reason} muted /></div></Panel>
    </div>
    <AccelerationEventDialog type={eventType} events={eventType ? eventDetails?.[eventType] || [] : []} summary={selectedEventSummary} onOpenChange={(open) => !open && setEventType(null)} />
  </div>;
}

function IntervalChart({ intervals, formal }) {
  const rows = intervals.map((row) => ({ time: timeLabel(row.interval_start_seconds), vehicles: row.observed_vehicle_count, crossings: row.crossing_count, speed: kmh(row.mean_speed_mps) }));
  return <div className="h-72"><ResponsiveContainer width="100%" height="100%"><AreaChart data={rows} margin={{ left: -12, right: 8 }}><defs><linearGradient id="trafficObserved" x1="0" y1="0" x2="0" y2="1"><stop offset="5%" stopColor="#2394ae" stopOpacity={0.35} /><stop offset="95%" stopColor="#2394ae" stopOpacity={0.02} /></linearGradient></defs><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="time" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={28} /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} /><Tooltip formatter={(value, name) => [number(value, name === "平均速度 km/h" ? 1 : 0), name]} /><Legend wrapperStyle={{ fontSize: 11 }} /><Area type="monotone" dataKey={formal ? "crossings" : "vehicles"} name={formal ? "偵測線交通量" : "區間有效軌跡"} stroke="#2394ae" strokeWidth={2} fill="url(#trafficObserved)" /><Line type="monotone" dataKey="speed" name="平均速度 km/h" stroke="#dd8b2b" strokeWidth={2} dot={false} /></AreaChart></ResponsiveContainer></div>;
}

function StatusRow({ label, ready, value = "", muted = false }) {
  return <div className="flex items-center justify-between gap-4 rounded-lg border border-border/70 px-3 py-2.5 text-sm"><span>{label}</span><span className={cn("text-xs font-semibold", ready ? "text-emerald-700" : muted ? "text-muted-foreground" : "text-amber-700")}>{value || (ready ? "可用" : "尚未設定")}</span></div>;
}

function FlowTab({ summary, intervals, classIntervals }) {
  const classes = (summary.classes || []).map((row) => ({ ...row, label: CLASS_LABELS[row.name] || row.name }));
  const directions = (summary.directions || []).map((row) => ({
    ...row,
    displayLabel: row.key === "up" || row.key === "aerial_y_decreasing" || row.label?.includes("向上") ? "上行"
      : row.key === "down" || row.key === "aerial_y_increasing" || row.label?.includes("向下") ? "下行"
        : row.label,
  }));
  return <div className="space-y-3">
    <div className="grid gap-3 xl:grid-cols-2">
      <Panel title="車種組成" exportName="traffic-vehicle-classes">
        <div className="h-48"><ResponsiveContainer width="100%" height="100%"><BarChart data={classes} layout="vertical" margin={{ left: 12, right: 28 }}><CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e5e7eb" /><XAxis type="number" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis type="category" dataKey="label" width={58} tick={{ fontSize: 11 }} axisLine={false} tickLine={false} /><Tooltip formatter={(value) => [`${number(value)} 條`, "有效軌跡"]} /><Bar dataKey="count" name="有效軌跡" fill="#2394ae" radius={[0, 5, 5, 0]} /></BarChart></ResponsiveContainer></div>
        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">{classes.map((row) => <div key={row.name} className="rounded-lg bg-secondary/50 p-2"><p className="text-xs text-muted-foreground">{row.label}</p><p className="mt-1 font-semibold tabular-nums">{number(row.count)} <span className="text-xs font-normal text-muted-foreground">{percent(row.share)}</span></p></div>)}</div>
      </Panel>
      <Panel title="分方向統計"><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground"><th className="pb-3 font-medium">方向</th><th className="pb-3 text-right font-medium">觀測軌跡</th><th className="pb-3 text-right font-medium">有效交通量</th><th className="pb-3 text-right font-medium">運行速度（扣除停止）</th></tr></thead><tbody>{directions.map((row) => <tr key={row.key} className="border-b border-border/60 last:border-0"><td className="py-3 font-medium">{row.displayLabel}</td><td className="py-3 text-right tabular-nums">{number(row.track_count)}</td><td className="py-3 text-right tabular-nums">{row.effective_track_count == null ? "尚未計算" : number(row.effective_track_count)}</td><td className="py-3 text-right tabular-nums">{number(kmh(row.mean_speed_mps), 1)} km/h</td></tr>)}</tbody></table></div></Panel>
    </div>
    <div className="grid gap-3 xl:grid-cols-2"><Panel title="流量與累積量趨勢" exportName="traffic-cumulative-trend"><CumulativeChart intervals={intervals} compact /></Panel><Panel title="車種時段變化" exportName="traffic-class-trend"><ClassTrendChart rows={classIntervals || []} compact /></Panel></div>
  </div>;
}

function CumulativeChart({ intervals, compact = false }) {
  const formal = intervals.some((row) => row.crossing_count !== null);
  const rows = intervals.map((row) => ({ time: timeLabel(row.interval_start_seconds), interval: formal ? row.crossing_count : row.observed_vehicle_count, cumulative: row.cumulative_crossing_count }));
  return <div className={compact ? "h-48" : "h-72"}><ResponsiveContainer width="100%" height="100%"><LineChart data={rows} margin={{ left: -12, right: 8 }}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="time" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={28} /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip /><Legend wrapperStyle={{ fontSize: 11 }} /><Line type="monotone" dataKey="interval" name={formal ? "區間交通量" : "區間有效軌跡"} stroke="#2394ae" strokeWidth={2} dot={false} />{formal && <Line type="monotone" dataKey="cumulative" name="累積交通量" stroke="#243d5b" strokeWidth={2} dot={false} />}</LineChart></ResponsiveContainer></div>;
}

function ClassTrendChart({ rows, compact = false }) {
  const formal = rows.some((row) => row.crossing_count !== null);
  const chartRows = Object.values(rows.reduce((result, row) => {
    const key = String(row.interval_start_seconds);
    result[key] ||= { time: timeLabel(row.interval_start_seconds) };
    result[key][`class_${row.class_id}`] = formal ? row.crossing_count : row.observed_vehicle_count;
    return result;
  }, {}));
  const classes = [...new Set(rows.map((row) => row.class_id))];
  const colors = { 2: "#2394ae", 3: "#8b5cf6", 5: "#f59e0b", 7: "#243d5b" };
  return <div className={compact ? "h-48" : "h-72"}><ResponsiveContainer width="100%" height="100%"><BarChart data={chartRows}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="time" tick={{ fontSize: 9 }} axisLine={false} tickLine={false} minTickGap={24} /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip /><Legend wrapperStyle={{ fontSize: 11 }} />{classes.map((classId) => <Bar key={classId} dataKey={`class_${classId}`} name={CLASS_ID_LABELS[classId] || `Class ${classId}`} stackId="class" fill={colors[classId] || "#94a3b8"} />)}</BarChart></ResponsiveContainer></div>;
}

function SpeedTab({ summary, cells, eventDetails = {} }) {
  const [eventType, setEventType] = useState(null);
  const speed = summary.speed_mps || {};
  const travelSpeed = summary.travel_speed_mps || {};
  const acceleration = summary.acceleration_mps2 || {};
  const braking = summary.hard_braking || {
    event_count: summary.events?.hard_braking,
    base_threshold_mps2: summary.events?.hard_braking_threshold_mps2,
  };
  const accelerating = summary.hard_acceleration || {
    event_count: summary.events?.hard_acceleration,
    base_threshold_mps2: summary.events?.hard_acceleration_threshold_mps2,
  };
  const speedHistogram = (speed.histogram || []).map((row) => ({ range: `${number(kmh(row.min), 0)}–${number(kmh(row.max), 0)}`, count: row.count }));
  const accelerationHistogram = (acceleration.histogram || []).map((row) => ({ range: `${number(row.min, 1)}–${number(row.max, 1)}`, count: row.count }));
  return <div className="space-y-3">
    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-6"><Card compact icon={Gauge} label="旅行空間平均速度" value={`${number(kmh(travelSpeed.mean), 1)} km/h`} detail="包含停止時間" /><Card compact icon={Gauge} label="運行空間平均速度" value={`${number(kmh(speed.mean), 1)} km/h`} detail="扣除停止時間" /><Card compact icon={Gauge} label="運行中位速度" value={`${number(kmh(speed.median), 1)} km/h`} /><Card compact icon={Gauge} label="運行 P85 速度" value={`${number(kmh(speed.p85), 1)} km/h`} detail="85% 的合格旅次不超過此值" tone="primary" /><Card compact icon={Activity} label="急加速候選事件" value={`${number(accelerating.event_count)} 件`} detail={`≥ ${number(accelerating.base_threshold_mps2, 1)} m/s² · 點擊查看`} tone="amber" onClick={() => setEventType("hard_acceleration")} /><Card compact icon={Activity} label="急減速候選事件" value={`${number(braking.event_count)} 件`} detail={`≤ ${number(braking.base_threshold_mps2, 1)} m/s² · 點擊查看`} tone="amber" onClick={() => setEventType("hard_braking")} /></div>
    <div className="grid items-stretch gap-3 xl:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
      <div className="grid gap-3"><HistogramPanel compact title="運行速度分布" description={`合格旅次 ${number(speed.count)} 筆；已扣除停止時間，最低 ${number(kmh(speed.min), 1)}、最高 ${number(kmh(speed.max), 1)} km/h。`} data={speedHistogram} color="#2394ae" unit="旅次" /><HistogramPanel compact title="縱向加減速度分布" description={`有效加速度樣本 ${number(acceleration.count)} 筆；連續超門檻樣本已合併為事件。`} data={accelerationHistogram} color="#dd8b2b" unit="樣本" /></div>
      <Panel title="距離正規化速度空間熱圖" description="每格以行駛距離加權速度著色；不會因慢車或停止車輛停留較久、樣本較多而支配結果。" exportName="traffic-speed-heatmap"><SpatialHeatmap cells={cells} compact /></Panel>
    </div>
    <AccelerationEventDialog type={eventType} events={eventType ? eventDetails?.[eventType] || [] : []} summary={eventType === "hard_braking" ? braking : accelerating} onOpenChange={(open) => !open && setEventType(null)} />
  </div>;
}

function AccelerationEventDialog({ type, events, summary, onOpenChange }) {
  const braking = type === "hard_braking";
  const title = braking ? "急減速候選事件" : "急加速候選事件";
  const directionLabel = (key) => key === "up" || key === "aerial_y_decreasing" ? "上行" : key === "down" || key === "aerial_y_increasing" ? "下行" : "—";
  const qualityLabel = (event) => {
    const flags = [...(event.quality_flags || []), ...(event.kinematics_quality_flags || [])];
    return flags.length ? flags.join("、") : "待影像 QA";
  };
  return <Dialog open={Boolean(type)} onOpenChange={onOpenChange}>
    <DialogContent className="max-h-[86vh] max-w-5xl overflow-hidden p-0">
      <DialogHeader className="border-b border-border px-5 py-4 pr-12"><DialogTitle className="font-display text-xl">{title}</DialogTitle><p className="text-xs text-muted-foreground">共 {number(summary?.event_count)} 件 · 判定門檻 {braking ? "≤" : "≥"} {number(summary?.base_threshold_mps2, 1)} m/s² · 門檻篩選結果，尚待軌跡與影像 QA</p></DialogHeader>
      <div className="max-h-[calc(86vh-84px)] overflow-y-auto px-5 pb-5">
        {events.length ? <table className="w-full text-sm"><thead className="sticky top-0 bg-background"><tr className="border-b border-border text-left text-xs text-muted-foreground"><th className="py-3 font-medium">事件</th><th className="py-3 font-medium">車輛 ID</th><th className="py-3 font-medium">關鍵時間／幀</th><th className="py-3 text-right font-medium">峰值</th><th className="py-3 text-right font-medium">當時速度</th><th className="py-3 text-right font-medium">持續</th><th className="py-3 text-right font-medium">方向／車道</th><th className="py-3 text-right font-medium">品質狀態</th></tr></thead><tbody>{events.map((event, index) => <tr key={event.id} className="border-b border-border/60 last:border-0"><td className="py-3 font-medium">{String(index + 1).padStart(2, "0")}</td><td className="py-3 tabular-nums">V{String(event.vehicle_id).padStart(4, "0")}</td><td className="py-3 tabular-nums"><span className="block">{timeLabel(event.critical_time_seconds)}</span><span className="text-[11px] text-muted-foreground">Frame {number(event.critical_frame)}</span></td><td className="py-3 text-right tabular-nums">{number(event.peak_acceleration_mps2, 2)} m/s²</td><td className="py-3 text-right tabular-nums">{event.speed_valid === false ? "—" : `${number(kmh(event.critical_speed_mps), 2)} km/h`}</td><td className="py-3 text-right tabular-nums">{number(event.duration_seconds, 2)} s</td><td className="py-3 text-right"><span className="block">{directionLabel(event.direction_key)}</span><span className="text-[11px] text-muted-foreground">{event.lane_id || "—"}</span></td><td className="max-w-40 py-3 text-right text-xs text-amber-700">{qualityLabel(event)}</td></tr>)}</tbody></table> : <p className="py-12 text-center text-sm text-muted-foreground">分析摘要有候選事件數，但目前 API 尚未提供事件明細。</p>}
      </div>
    </DialogContent>
  </Dialog>;
}

function HistogramPanel({ title, description, data, color, unit, compact = false }) {
  return <Panel title={title} description={description} exportName={`traffic-${title}`}><div className={compact ? "h-36" : "h-64"}><ResponsiveContainer width="100%" height="100%"><BarChart data={data}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="range" tick={{ fontSize: 9 }} axisLine={false} tickLine={false} interval="preserveStartEnd" /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip formatter={(value) => [`${number(value)} ${unit}`, "數量"]} /><Bar dataKey="count" fill={color} radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div></Panel>;
}

function SpatialHeatmap({ cells, compact = false }) {
  const geometry = useMemo(() => {
    if (!cells?.length) return null;
    const xs = cells.map((cell) => cell.cell_x), ys = cells.map((cell) => cell.cell_y);
    const values = cells.map((cell) => Number(cell.mean_speed_distance_weighted_mps || 0) * 3.6);
    return { minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys), maxValue: Math.max(...values, 1) };
  }, [cells]);
  if (!geometry) return <p className="rounded-lg bg-muted/40 p-5 text-center text-sm text-muted-foreground">沒有可繪製的空間格網。</p>;
  const columns = geometry.maxX - geometry.minX + 1, rows = geometry.maxY - geometry.minY + 1;
  const color = (value) => { const ratio = Math.min(1, Math.max(0, value / geometry.maxValue)); return `hsl(${205 - ratio * 175} 72% ${58 - ratio * 12}%)`; };
  return <div><div className="overflow-hidden rounded-xl border border-border bg-slate-950/95 p-3"><svg viewBox={`0 0 ${columns} ${rows}`} className={cn("w-full", compact ? "max-h-[430px]" : "max-h-[520px]")} role="img" aria-label="距離正規化速度空間熱圖" preserveAspectRatio="xMidYMid meet">{cells.map((cell) => { const value = Number(cell.mean_speed_distance_weighted_mps || 0) * 3.6; return <rect key={`${cell.cell_x}-${cell.cell_y}`} x={cell.cell_x - geometry.minX} y={cell.cell_y - geometry.minY} width="0.94" height="0.94" rx="0.08" fill={color(value)}><title>{`${number(value, 1)} km/h · 距離 ${number(cell.distance_traveled_m, 1)} m`}</title></rect>; })}</svg></div><div className="mt-3 flex items-center justify-between gap-3 text-[11px] text-muted-foreground"><span>低速</span><span className="h-2 flex-1 rounded-full bg-gradient-to-r from-sky-400 via-emerald-400 to-orange-500" /><span>高速 · 最高 {number(geometry.maxValue, 1)} km/h</span></div></div>;
}

function TravelTab({ summary, availability }) {
  const travel = summary.travel_time_seconds || {}, delay = summary.delay_seconds || {}, operation = summary.stops || summary.operation || {};
  const effective = summary.effective_trajectory_metrics || {};
  const stopsConfigured = availability.stop_and_go === true && operation.configured !== false;
  return <div className="space-y-5">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"><Card icon={Timer} label="平均有效軌跡旅行時間" value={seconds(travel.mean)} detail={availability.travel_time ? `${number(travel.count)} 條合格軌跡；以首末有效物理觀測時間計` : "尚無可用的合格軌跡時間"} /><Card icon={Clock3} label="P85 有效軌跡旅行時間" value={seconds(travel.p85)} detail="同一批合格有效軌跡" /><Card icon={Activity} label="平均延誤" value={seconds(delay.mean)} detail={availability.delay ? `觀測時間減同段自由流時間（${number(effective.free_flow_speed_kmh, 1)} km/h）` : "需設定有效軌跡自由流速度基準"} tone={availability.delay ? "emerald" : "amber"} /><Card icon={Route} label="停走次數" value={stopsConfigured ? `${number(operation.stop_go_count)} 次` : "尚未設定"} detail={stopsConfigured ? `停止門檻 ≤ ${number(operation.stop_speed_mps, 1)} m/s` : "需先設定完整的五個停走判定參數並重新分析"} tone={stopsConfigured ? "accent" : "amber"} /></div>
    <div className="grid gap-5 xl:grid-cols-2">
      <Panel title="有效軌跡旅行時間與延誤" description="使用方向正確且縱向進度至少達路長 1/4 的合併軌跡；時間取首末有效物理觀測跨度，結果代表部分觀測路段。"><div className="space-y-3"><Availability available={availability.travel_time} title={availability.travel_time ? "有效軌跡旅行時間可用" : "有效軌跡旅行時間尚未計算"}>{availability.travel_time ? `${number(effective.travel_time_count)} 條有效軌跡；全路段入口至出口旅行時間另行區分。` : "需先重算有效軌跡指標。"}</Availability><Availability available={availability.delay} title={availability.delay ? "有效軌跡自由流基準已設定" : "平均延誤尚未啟用"}>{availability.delay ? effective.delay_formula : "缺少此 Run 明確設定的自由流速度基準；不使用其他案例的值。"}</Availability></div></Panel>
      <Panel title="運行時間組成" description="停止時間按速度門檻積分；停走次數需滿足最短停止時間及持續恢復時間。">{stopsConfigured ? <div className="space-y-4"><MetricBar label="行駛時間" value={operation.moving_time_seconds} total={Number(operation.moving_time_seconds || 0) + Number(operation.stopped_time_seconds || 0)} color="bg-accent" /><MetricBar label="停止時間" value={operation.stopped_time_seconds} total={Number(operation.moving_time_seconds || 0) + Number(operation.stopped_time_seconds || 0)} color="bg-amber-500" /><div className="grid grid-cols-2 gap-3"><div className="rounded-lg bg-secondary/55 p-3"><p className="text-xs text-muted-foreground">停止事件</p><p className="mt-1 font-semibold">{number(operation.stop_episode_count)} 次</p></div><div className="rounded-lg bg-secondary/55 p-3"><p className="text-xs text-muted-foreground">停走事件</p><p className="mt-1 font-semibold">{number(operation.stop_go_count)} 次</p></div></div></div> : <Availability available={false} title="停走判定尚未設定">五個參數尚未由使用者確認，因此舊結果不顯示，也不視為有效停走分析。</Availability>}</Panel>
    </div>
  </div>;
}

function MetricBar({ label, value, total, color }) {
  const ratio = total > 0 ? Math.min(100, Number(value || 0) / total * 100) : 0;
  return <div><div className="mb-1.5 flex justify-between gap-3 text-xs"><span className="font-medium">{label}</span><span className="tabular-nums text-muted-foreground">{duration(value)} · {number(ratio, 1)}%</span></div><div className="h-2 overflow-hidden rounded-full bg-secondary"><div className={cn("h-full rounded-full", color)} style={{ width: `${ratio}%` }} /></div></div>;
}

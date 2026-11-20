import React, { useEffect, useMemo, useRef, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Activity, Clock3, Gauge, MapPinned, Search } from "lucide-react";
import { api } from "@/api/client";
import ImageOverlayViewer from "@/components/ui/ImageOverlayViewer";
import PngExportButton from "@/components/ui/PngExportButton";
import { cn } from "@/lib/utils";
import { downloadCanvasAsPng, loadImageFromUrl } from "@/lib/pngExport";
import SynchronizedHlsPlayer from "./SynchronizedHlsPlayer";

const PAGE_SIZE = 20;
const CLASS_NAMES = { 0: "行人", 1: "自行車", 2: "小客車", 3: "機車", 5: "公車", 7: "大型車" };

const formatTime = (seconds, precise = false) => {
  if (!Number.isFinite(Number(seconds))) return "—";
  const value = Math.max(0, Number(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const secs = precise ? (value % 60).toFixed(1).padStart(4, "0") : String(Math.floor(value % 60)).padStart(2, "0");
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${secs}`;
};
const fixed = (value, digits = 1) => Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : "—";
const kmh = (value) => Number.isFinite(Number(value)) ? Number(value) * 3.6 : null;

export default function VideoTrajectory({ project }) {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [tracks, setTracks] = useState({ items: [], total: 0, loading: true, error: "" });
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState({ data: null, loading: false, error: "" });
  const [currentTime, setCurrentTime] = useState(0);
  const [seekTime, setSeekTime] = useState(null);
  const [playerExpanded, setPlayerExpanded] = useState(false);
  const [highlightExpired, setHighlightExpired] = useState(false);
  const selectedEndTime = Number(detail.data?.track?.last_frame) / Number(project.fps);
  const trajectoryEnded = Number.isFinite(selectedEndTime) && currentTime >= selectedEndTime;

  useEffect(() => {
    setHighlightExpired(false);
    if (!trajectoryEnded || selectedId == null) return undefined;
    // Start once at the track's end, not again on every video time update.
    // Wall-clock time also clears the frame when playback is paused or ended.
    const timer = window.setTimeout(() => setHighlightExpired(true), 5000);
    return () => window.clearTimeout(timer);
  }, [trajectoryEnded, selectedId, project.run, detail.data]);

  const trackingStream = project.streams?.tracking || [];
  const selectedVideoSample = useMemo(() => {
    const samples = (detail.data?.samples || []).filter((sample) => Number.isFinite(sample.bbox_x1) && Number.isFinite(sample.bbox_y1) && Number.isFinite(sample.bbox_x2) && Number.isFinite(sample.bbox_y2));
    if (!samples.length || selectedId == null || highlightExpired) return null;
    const nearest = samples.reduce((best, sample) => Math.abs(sample.time_seconds - currentTime) < Math.abs(best.time_seconds - currentTime) ? sample : best, samples[0]);
    return { ...nearest, label: `V${String(selectedId).padStart(4, "0")}` };
  }, [currentTime, detail.data, selectedId, highlightExpired]);

  useEffect(() => {
    if (!project.run) return;
    let active = true;
    setTracks((value) => ({ ...value, loading: true, error: "" }));
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (search) params.set("search", search);
    api.request(`/api/runs/${project.run}/tracks?${params}`).then((result) => {
      if (!active) return;
      setTracks({ items: result.items, total: result.total, loading: false, error: "" });
      // The list page and selected vehicle are independent. Keep the current
      // vehicle while paging; only choose the first item during initial load.
      setSelectedId((current) => current ?? result.items[0]?.vehicle_id ?? null);
    }).catch((error) => active && setTracks({ items: [], total: 0, loading: false, error: error.message || "無法載入車輛軌跡" }));
    return () => { active = false; };
  }, [offset, project.run, search]);

  useEffect(() => {
    if (!project.run || selectedId == null) return;
    let active = true;
    setDetail({ data: null, loading: true, error: "" });
    api.request(`/api/runs/${project.run}/tracks/${selectedId}/samples?max_points=1800`).then((data) => {
      if (!active) return;
      setDetail({ data, loading: false, error: "" });
      const start = Number(data.track.first_frame) / Number(project.fps || 1);
      setSeekTime({ time: start, requestId: Date.now() });
      setCurrentTime(start);
    }).catch((error) => active && setDetail({ data: null, loading: false, error: error.message || "無法載入軌跡明細" }));
    return () => { active = false; };
  }, [project.fps, project.run, selectedId]);

  if (!project.run) return <EmptyState message="這支影片尚未建立分析 Run。" />;
  const selectedTrack = tracks.items.find((track) => track.vehicle_id === selectedId) || detail.data?.track;

  return (
    <div className="space-y-4">
      <section className={cn("grid items-stretch gap-4", playerExpanded ? "lg:grid-cols-1" : "lg:h-[400px] lg:grid-cols-[minmax(0,.95fr)_minmax(430px,1.05fr)]")}>
        <SynchronizedHlsPlayer leftUrl={trackingStream} leftTitle={selectedId == null ? "原始影片軌跡" : `原始影片軌跡 · V${String(selectedId).padStart(4, "0")}`} compact={!playerExpanded} highlight={selectedVideoSample} sourceWidth={project.width || 1920} sourceHeight={project.height || 1080} frameRate={project.fps} seekToSeconds={seekTime} onTimeChange={setCurrentTime} onExpandedChange={setPlayerExpanded} />
        <div className={cn("h-[400px] min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft lg:h-full", playerExpanded ? "hidden" : "flex")}>
          <div className="border-b border-border p-3">
            <div className="flex items-baseline justify-between gap-3"><h3 className="font-display text-sm font-bold">Vehicle ID</h3><span className="text-[10px] text-muted-foreground">有效軌跡 {tracks.total.toLocaleString()}</span></div>
            <form className="mt-2 flex gap-2" onSubmit={(event) => { event.preventDefault(); setOffset(0); setSearch(query.trim()); }}>
              <div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" /><input value={query} onChange={(event) => setQuery(event.target.value.replace(/\D/g, ""))} placeholder="Vehicle ID" aria-label="Vehicle ID" className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-3 text-xs outline-none focus:border-primary" /></div>
              <button type="submit" className="rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground hover:bg-primary/90">搜尋</button>
            </form>
          </div>
          <div className="grid h-0 min-h-0 flex-1 grid-cols-2 content-start overflow-hidden lg:grid-cols-3 xl:grid-cols-4">
            {tracks.loading && <ListMessage>載入車輛中…</ListMessage>}
            {tracks.error && <ListMessage tone="error">{tracks.error}</ListMessage>}
            {!tracks.loading && !tracks.error && !tracks.items.length && <ListMessage>找不到車輛</ListMessage>}
            {tracks.items.map((track) => {
              const start = Number(track.first_frame) / Number(project.fps || 1);
              const end = Number(track.last_frame) / Number(project.fps || 1);
              return <button key={track.vehicle_id} type="button" onClick={() => setSelectedId(track.vehicle_id)} className={cn("min-w-0 border-b border-r border-border px-2 py-1.5 text-left transition-colors hover:bg-muted/50", selectedId === track.vehicle_id && "bg-accent/10")}>
                <span className="block font-mono text-xs font-bold text-accent">V{String(track.vehicle_id).padStart(4, "0")}</span>
                <span className="block truncate font-mono text-[8px] leading-3 text-muted-foreground">{formatTime(start)}–{formatTime(end)}</span>
              </button>;
            })}
          </div>
          {tracks.total > PAGE_SIZE && <div className="flex items-center justify-between border-t border-border px-2 py-2 text-[11px]">
            <div className="flex items-center gap-0.5">
              <button disabled={offset === 0} onClick={() => setOffset(0)} className="rounded px-1.5 py-1 hover:bg-muted disabled:opacity-30">第一頁</button>
              <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} className="rounded px-1.5 py-1 hover:bg-muted disabled:opacity-30">上一頁</button>
            </div>
            <span className="text-muted-foreground">{Math.floor(offset / PAGE_SIZE) + 1} / {Math.ceil(tracks.total / PAGE_SIZE)}</span>
            <div className="flex items-center gap-0.5">
              <button disabled={offset + PAGE_SIZE >= tracks.total} onClick={() => setOffset(offset + PAGE_SIZE)} className="rounded px-1.5 py-1 hover:bg-muted disabled:opacity-30">下一頁</button>
              <button disabled={offset + PAGE_SIZE >= tracks.total} onClick={() => setOffset(Math.floor((tracks.total - 1) / PAGE_SIZE) * PAGE_SIZE)} className="rounded px-1.5 py-1 hover:bg-muted disabled:opacity-30">最後頁</button>
            </div>
          </div>}
        </div>
      </section>

      <div className="min-w-0 space-y-3">
        {detail.loading && <EmptyState message="載入選取車輛的軌跡與運動資料…" />}
        {detail.error && <EmptyState message={detail.error} error />}
        {detail.data && selectedTrack && <VehicleDetail data={detail.data} track={selectedTrack} fps={project.fps} aerialmapUrl={project.aerialmapUrl} currentTime={currentTime} onSeek={(time) => { setSeekTime({ time, requestId: Date.now() }); setCurrentTime(time); }} />}
      </div>
    </div>
  );
}

function VehicleDetail({ data, track, fps, aerialmapUrl, currentTime, onSeek }) {
  const start = Number(track.first_frame) / Number(fps || 1);
  const end = Number(track.last_frame) / Number(fps || 1);
  const chartData = useMemo(() => data.samples.map((sample) => ({
    ...sample,
    physical_time_seconds: Number.isFinite(Number(sample.physical_time_seconds)) ? Number(sample.physical_time_seconds) : Number(sample.time_seconds),
    speed_kmh: sample.speed_mps == null ? null : sample.speed_mps * 3.6,
  })), [data.samples]);
  const current = useMemo(() => chartData.reduce((nearest, sample) => Math.abs(sample.time_seconds - currentTime) < Math.abs(nearest.time_seconds - currentTime) ? sample : nearest, chartData[0]), [chartData, currentTime]);
  const stats = data.motion_summary;
  return <>
    <div className="grid gap-4 lg:grid-cols-3 lg:items-stretch">
      <section className="rounded-xl border border-border bg-card p-4 shadow-soft"><div className="flex items-center justify-between gap-3"><div><h3 className="font-display text-sm font-bold">鳥瞰軌跡</h3><p className="mt-0.5 text-xs text-muted-foreground">固定場址座標 · {formatTime(currentTime, true)}</p></div><MapPinned className="h-4 w-4 text-accent" /></div><TrajectoryPlot samples={chartData} current={current} backgroundUrl={aerialmapUrl} bounds={data.coordinate_bounds} filename={`V${String(track.vehicle_id).padStart(4, "0")}-aerial-trajectory`} /></section>
      <MotionChart compact title="速度" unit="km/h" data={chartData} dataKey="speed_kmh" color="#168ca5" currentTime={currentTime} onSeek={onSeek} exportName={`V${String(track.vehicle_id).padStart(4, "0")}-speed`} />
      <MotionChart compact title="縱向加速度" unit="m/s²" data={chartData} dataKey="acceleration_mps2" color="#e07a38" currentTime={currentTime} onSeek={onSeek} exportName={`V${String(track.vehicle_id).padStart(4, "0")}-acceleration`} />
    </div>
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 px-1 text-[10px] text-muted-foreground">
      <span className="font-mono font-bold text-accent">V{String(track.vehicle_id).padStart(4, "0")}</span>
      <span>{CLASS_NAMES[track.class_id] || `類別 ${track.class_id ?? "—"}`} · {data.sample_count.toLocaleString()} 點</span>
      <CompactMetric icon={Clock3} label="播放器時間" value={`${formatTime(start)}–${formatTime(end)}`} />
      {data.motion_source === "physical_kinematics" && chartData.length > 0 && <CompactMetric icon={Clock3} label="物理時間" value={`${formatTime(chartData[0].physical_time_seconds, true)}–${formatTime(chartData.at(-1).physical_time_seconds, true)}`} />}
      <CompactMetric icon={Gauge} label="平均／最高速度" value={`${fixed(kmh(stats.mean_speed_mps))}／${fixed(kmh(stats.max_speed_mps))} km/h`} />
      <CompactMetric icon={Activity} label="加速度範圍" value={`${fixed(stats.min_acceleration_mps2, 2)}～${fixed(stats.max_acceleration_mps2, 2)} m/s²`} />
      <CompactMetric icon={MapPinned} label="軌跡長度" value={`${fixed(track.path_length_meters)} m`} />
      <button type="button" onClick={() => onSeek(start)} className="text-[10px] font-semibold text-primary hover:underline">跳至首次出現</button>
    </div>
  </>;
}

function TrajectoryPlot({ samples, current, backgroundUrl, bounds, filename }) {
  const points = samples.filter((sample) => Number.isFinite(sample.x) && Number.isFinite(sample.y));
  const width = Math.max(Number(bounds?.max_x) - Number(bounds?.min_x || 0), 1);
  const height = Math.max(Number(bounds?.max_y) - Number(bounds?.min_y || 0), 1);
  const minX = Number(bounds?.min_x || 0);
  const minY = Number(bounds?.min_y || 0);
  if (!points.length) return <div className="mt-3 flex h-64 items-center justify-center rounded-lg bg-secondary/40 text-sm text-muted-foreground">這輛車沒有鳥瞰座標</div>;
  // aerial_x_m / aerial_y_m are imported from the legacy aerial grid, whose
  // origin is the top-left of aerialmap.jpg (Y increases down the image).
  // Do not invert Y here or vehicles near the top of the source image are
  // rendered near the bottom of the bird's-eye image.
  const mapped = points.map((point) => ({ x: point.x - minX, y: point.y - minY }));
  const path = mapped.map((point) => `${point.x},${point.y}`).join(" ");
  const currentX = current?.x - minX;
  const currentY = current?.y - minY;
  const exportComposite = async () => {
    const image = backgroundUrl ? await loadImageFromUrl(backgroundUrl) : null;
    const canvas = document.createElement("canvas");
    canvas.width = image?.naturalWidth || 1200;
    canvas.height = image?.naturalHeight || Math.round(canvas.width * height / width);
    const context = canvas.getContext("2d");
    if (image) context.drawImage(image, 0, 0, canvas.width, canvas.height);
    else {
      context.fillStyle = "#0f172a";
      context.fillRect(0, 0, canvas.width, canvas.height);
    }
    const toCanvas = (point) => ({ x: point.x / width * canvas.width, y: point.y / height * canvas.height });
    const canvasPoints = mapped.map(toCanvas);
    const trace = (strokeStyle, lineWidth) => {
      context.beginPath();
      canvasPoints.forEach((point, index) => index ? context.lineTo(point.x, point.y) : context.moveTo(point.x, point.y));
      context.strokeStyle = strokeStyle;
      context.lineWidth = lineWidth;
      context.lineCap = "round";
      context.lineJoin = "round";
      context.stroke();
    };
    trace("rgba(15,23,42,.85)", 8);
    trace("#22d3ee", 4);
    const dot = (point, color, radius) => {
      context.beginPath();
      context.arc(point.x, point.y, radius, 0, Math.PI * 2);
      context.fillStyle = color;
      context.fill();
    };
    dot(canvasPoints[0], "#34d399", 7);
    dot(canvasPoints.at(-1), "#fb7185", 7);
    if (Number.isFinite(currentX) && Number.isFinite(currentY)) {
      const marker = toCanvas({ x: currentX, y: currentY });
      dot(marker, "#ffffff", 6);
    }
    await downloadCanvasAsPng(canvas, filename);
  };
  return <div className="mt-3 h-64"><ImageOverlayViewer backgroundUrl={backgroundUrl} viewBox={{ minX: 0, minY: 0, width, height }} ariaLabel="選取車輛的鳥瞰軌跡" filename={filename} onExport={exportComposite}>
      <polyline points={path} fill="none" stroke="rgba(15,23,42,.8)" strokeWidth="6" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />
      <polyline points={path} fill="none" stroke="#22d3ee" strokeWidth="3" vectorEffect="non-scaling-stroke" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={mapped[0].x} cy={mapped[0].y} r="0.42" fill="#34d399" />
      <circle cx={mapped.at(-1).x} cy={mapped.at(-1).y} r="0.42" fill="#fb7185" />
      {Number.isFinite(currentX) && Number.isFinite(currentY) && <><circle cx={currentX} cy={currentY} r="0.8" fill="none" stroke="white" strokeWidth="0.2" /><circle cx={currentX} cy={currentY} r="0.32" fill="white" /></>}
    </ImageOverlayViewer></div>;
}

function MotionChart({ title, unit, data, dataKey, color, currentTime, onSeek, exportName }) {
  const chartRef = useRef(null);
  const currentSample = data.reduce((nearest, sample) => Math.abs(sample.time_seconds - currentTime) < Math.abs(nearest.time_seconds - currentTime) ? sample : nearest, data[0]);
  const currentPhysicalTime = currentSample?.physical_time_seconds;
  const seekFromChart = (state) => {
    const sample = state?.activePayload?.[0]?.payload;
    if (Number.isFinite(Number(sample?.time_seconds))) onSeek(Number(sample.time_seconds));
  };
  return <section ref={chartRef} className="rounded-xl border border-border bg-card p-4 shadow-soft"><div className="flex items-start justify-between gap-3"><div><h3 className="font-display text-sm font-bold">{title}</h3><p className="mt-0.5 text-xs text-muted-foreground">橫軸為物理時間；點擊後換算至播放器媒體時間</p></div><PngExportButton targetRef={chartRef} filename={exportName || title} /></div><div className="mt-4 h-64"><ResponsiveContainer width="100%" height="100%"><LineChart data={data} onClick={seekFromChart}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" /><XAxis dataKey="physical_time_seconds" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(value) => formatTime(value)} tick={{ fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} unit={` ${unit}`} width={58} /><Tooltip labelFormatter={(value) => `物理時間 ${formatTime(value, true)}`} formatter={(value) => [fixed(value, 2), `${title} (${unit})`]} /><ReferenceLine x={currentPhysicalTime} stroke="#dc2626" strokeWidth={1.5} /><Line type="monotone" dataKey={dataKey} name={title} stroke={color} strokeWidth={1.8} dot={false} connectNulls isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>;
}

function CompactMetric({ icon: Icon, label, value }) { return <span className="inline-flex items-center gap-1 whitespace-nowrap"><Icon className="h-3 w-3 text-accent" /><span>{label} <strong className="font-semibold text-foreground">{value}</strong></span></span>; }
function EmptyState({ message, error = false }) { return <div className={cn("flex min-h-48 items-center justify-center rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground", error && "border-red-200 text-red-700")}>{message}</div>; }
function ListMessage({ children, tone }) { return <div className={cn("col-span-full p-6 text-center text-sm text-muted-foreground", tone === "error" && "text-red-700")}>{children}</div>; }

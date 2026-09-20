import React, { useEffect, useMemo, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Filter,
  MapPinned,
  RotateCcw,
  Search,
} from "lucide-react";
import { api } from "@/api/client";
import ImageOverlayViewer from "@/components/ui/ImageOverlayViewer";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 8;
const GEOMETRY_LABELS = {
  shared_corridor_zone: "共用走廊",
  transverse_conflict_zone: "橫向交會",
};
const STATUS_LABELS = {
  stable: "穩定",
  boundary_sensitive: "邊界敏感",
  precision_unvalidated: "精度未驗證",
};
const STATUS_STYLES = {
  stable: "bg-emerald-100 text-emerald-700",
  boundary_sensitive: "bg-amber-100 text-amber-800",
  precision_unvalidated: "bg-slate-100 text-slate-700",
};
const ZONE_COLORS = {
  shared_corridor_zone: "#06b6d4",
  transverse_conflict_zone: "#d946ef",
};

const fixed = (value, digits = 3) => Number.isFinite(Number(value))
  ? Number(value).toFixed(digits)
  : "—";

const formatTime = (seconds) => {
  if (!Number.isFinite(Number(seconds))) return "—";
  const value = Math.max(0, Number(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const remainder = (value % 60).toFixed(3).padStart(6, "0");
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${remainder}`;
};

const vehicleLabel = (value) => `V${String(value).padStart(4, "0")}`;
const eventLabel = (id) => id ? `CF-${String(id).slice(0, 8).toUpperCase()}` : "—";

export default function ConflictZones({ project, onOpenConflict }) {
  const [zoneNumber, setZoneNumber] = useState("");
  const [vehicleId, setVehicleId] = useState("");
  const [geometryKind, setGeometryKind] = useState("");
  const [measurementStatus, setMeasurementStatus] = useState("");
  const [applied, setApplied] = useState({
    zoneNumber: "",
    vehicleId: "",
    geometryKind: "",
    measurementStatus: "",
  });
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  const [result, setResult] = useState({ data: null, loading: true, error: "" });

  useEffect(() => {
    if (!project?.run) return;
    let active = true;
    setResult((value) => ({ ...value, loading: true, error: "" }));
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(offset),
    });
    if (applied.zoneNumber) params.set("zone_number", applied.zoneNumber);
    if (applied.vehicleId) params.set("vehicle_id", applied.vehicleId);
    if (applied.geometryKind) params.set("geometry_kind", applied.geometryKind);
    if (applied.measurementStatus) params.set("measurement_status", applied.measurementStatus);
    api.request(`/api/runs/${project.run}/conflict-zones?${params}`).then((data) => {
      if (!active) return;
      setResult({ data, loading: false, error: "" });
      setSelectedId((current) => (
        current && data.map_points.some((point) => point.id === current)
          ? current
          : data.items[0]?.id || null
      ));
    }).catch((error) => {
      if (active) {
        setResult({
          data: null,
          loading: false,
          error: error.message || "無法載入 TTC 前置 Conflict Zones",
        });
      }
    });
    return () => { active = false; };
  }, [applied, offset, project?.run]);

  const data = result.data;
  const summary = data?.summary || {};
  const selectedZone = data?.items?.find((zone) => zone.id === selectedId) || null;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil((data?.total || 0) / PAGE_SIZE));
  const bounds = data?.analysis?.coordinate_bounds;
  const viewBox = useMemo(() => ({
    minX: Number(bounds?.min_x) || 0,
    minY: Number(bounds?.min_y) || 0,
    width: Math.max(Number(bounds?.max_x) - Number(bounds?.min_x || 0), 1),
    height: Math.max(Number(bounds?.max_y) - Number(bounds?.min_y || 0), 1),
  }), [bounds]);

  if (!project?.run) return <PanelState message="這支影片尚未建立分析 Run。" />;

  const applyFilters = () => {
    setApplied({ zoneNumber, vehicleId, geometryKind, measurementStatus });
    setOffset(0);
    setSelectedId(null);
  };

  const resetFilters = () => {
    setZoneNumber("");
    setVehicleId("");
    setGeometryKind("");
    setMeasurementStatus("");
    setApplied({ zoneNumber: "", vehicleId: "", geometryKind: "", measurementStatus: "" });
    setOffset(0);
    setSelectedId(null);
  };

  const selectMapPoint = (point) => {
    const index = (data?.map_points || []).findIndex((item) => item.id === point.id);
    setSelectedId(point.id);
    if (index >= 0) setOffset(Math.floor(index / PAGE_SIZE) * PAGE_SIZE);
  };

  return (
    <div className="flex h-[calc(100dvh-110px)] flex-col gap-3 overflow-hidden">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 rounded-xl border border-border bg-card px-3 shadow-soft">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="font-display text-base font-bold">TTC 前置 Conflict Zones</h3>
            {data?.analysis && <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">v{data.analysis.version}</span>}
          </div>
          <p className="truncate text-[10px] text-muted-foreground">有效軌跡先建立的共用道路區域；Zone 是幾何調查結果，不等同碰撞或 TTC 事件。</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <SummaryBadge label="全體 Zones" value={summary.conflict_zone_count} accent />
          <SummaryBadge label="配對觀測" value={summary.pair_observation_count} />
          <div className="hidden items-center gap-1.5 xl:flex">
            <SummaryBadge label="共用走廊" value={summary.shared_corridor_zone_count} />
            <SummaryBadge label="橫向交會" value={summary.transverse_conflict_zone_count} />
            <SummaryBadge label="穩定" value={summary.stable_count} />
            <SummaryBadge label="邊界敏感" value={summary.boundary_sensitive_count} warning />
          </div>
        </div>
      </header>

      <section className="flex h-12 shrink-0 items-center gap-2 rounded-xl border border-border bg-card px-2.5 shadow-soft">
        <Filter className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <NumberFilter value={zoneNumber} onChange={setZoneNumber} label="Zone 編號" min="1" onEnter={applyFilters} />
        <NumberFilter value={vehicleId} onChange={setVehicleId} label="車輛 ID" min="0" onEnter={applyFilters} />
        <select value={geometryKind} onChange={(event) => setGeometryKind(event.target.value)} aria-label="Zone 類型" className="h-8 w-36 rounded-lg border border-border bg-background px-2 text-xs">
          <option value="">全部類型</option>
          <option value="shared_corridor_zone">共用走廊</option>
          <option value="transverse_conflict_zone">橫向交會</option>
        </select>
        <select value={measurementStatus} onChange={(event) => setMeasurementStatus(event.target.value)} aria-label="量測狀態" className="h-8 w-36 rounded-lg border border-border bg-background px-2 text-xs">
          <option value="">全部量測狀態</option>
          <option value="stable">穩定</option>
          <option value="boundary_sensitive">邊界敏感</option>
          <option value="precision_unvalidated">精度未驗證</option>
        </select>
        <button type="button" onClick={applyFilters} className="inline-flex h-8 items-center gap-1 rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground"><Search className="h-3.5 w-3.5" />查詢</button>
        <button type="button" onClick={resetFilters} className="flex h-8 w-8 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted" aria-label="重設條件" title="重設條件"><RotateCcw className="h-3.5 w-3.5" /></button>
        <span className="ml-auto text-[10px] text-muted-foreground">符合條件 {data?.total ?? 0} 個</span>
      </section>

      <div className="grid min-h-0 flex-1 grid-rows-[minmax(300px,1.15fr)_minmax(235px,.85fr)] gap-3">
        <section className="grid min-h-0 gap-3 lg:grid-cols-[minmax(0,1.5fr)_minmax(330px,.7fr)]">
          <ZoneMap
            backgroundUrl={project.aerialmapUrl}
            points={data?.map_points || []}
            selectedId={selectedId}
            onSelect={selectMapPoint}
            viewBox={viewBox}
          />
          <ZoneInspector zone={selectedZone} loading={result.loading} error={result.error} onOpenConflict={onOpenConflict} />
        </section>
        <ZoneTable
          data={data}
          loading={result.loading}
          error={result.error}
          selectedId={selectedId}
          onSelect={setSelectedId}
          offset={offset}
          page={page}
          pages={pages}
          onOffsetChange={setOffset}
        />
      </div>
    </div>
  );
}

function NumberFilter({ value, onChange, label, min, onEnter }) {
  return <input value={value} onChange={(event) => onChange(event.target.value)} onKeyDown={(event) => event.key === "Enter" && onEnter()} type="number" min={min} step="1" placeholder={label} aria-label={label} className="h-8 w-28 rounded-lg border border-border bg-background px-2 text-xs outline-none" />;
}

function SummaryBadge({ label, value, accent = false, warning = false }) {
  return <span className={cn("rounded-md bg-secondary px-2 py-1 text-[10px] text-muted-foreground", accent && "bg-cyan-50 text-cyan-800", warning && "bg-amber-50 text-amber-800")}><strong className="mr-1 font-mono text-xs text-foreground">{value ?? 0}</strong>{label}</span>;
}

function ZoneMap({ backgroundUrl, points, selectedId, onSelect, viewBox }) {
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-9 shrink-0 items-center justify-between border-b border-border bg-slate-950 px-3 text-white">
      <div><span className="text-xs font-semibold">Conflict Zone 鳥瞰圖</span><span className="ml-2 text-[9px] text-white/50">{points.length} 個</span></div>
      <div className="flex items-center gap-3 text-[9px]"><Legend color="#06b6d4" label="共用走廊" /><Legend color="#d946ef" label="橫向交會" /></div>
    </div>
    <div className="min-h-0 flex-1 p-2">
      <ImageOverlayViewer backgroundUrl={backgroundUrl} viewBox={viewBox} ariaLabel="TTC 前置 Conflict Zone 鳥瞰圖" filename="pre-ttc-conflict-zones" onExport={null} className="">
        {points.map((point) => {
          const selected = point.id === selectedId;
          const radius = Math.max(0.18, Math.min(Number(point.precision_radius_m) || 0.35, 1.5));
          const color = ZONE_COLORS[point.geometry_kind] || "#64748b";
          return <g key={point.id} data-overlay-interactive="true" onClick={() => onSelect(point)} className="cursor-pointer">
            <circle cx={point.aerial_x} cy={point.aerial_y} r={radius} fill={color} fillOpacity={selected ? 0.42 : 0.18} stroke={color} strokeWidth={selected ? 0.16 : 0.08} vectorEffect="non-scaling-stroke" />
            <circle cx={point.aerial_x} cy={point.aerial_y} r={selected ? 0.34 : 0.18} fill={color} stroke="white" strokeWidth="0.08" vectorEffect="non-scaling-stroke" />
            {selected && <text x={Number(point.aerial_x) + 0.42} y={Number(point.aerial_y) - 0.35} fontSize="0.62" fontWeight="700" fill="white" stroke="#0f172a" strokeWidth="0.05">Z{point.zone_number}</text>}
            <title>Zone {point.zone_number} · {GEOMETRY_LABELS[point.geometry_kind] || point.geometry_kind}</title>
          </g>;
        })}
      </ImageOverlayViewer>
    </div>
  </div>;
}

function Legend({ color, label }) {
  return <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />{label}</span>;
}

function ZoneInspector({ zone, loading, error, onOpenConflict }) {
  if (loading && !zone) return <PanelState message="載入 Conflict Zones…" />;
  if (error) return <PanelState message={error} error />;
  if (!zone) return <PanelState message="請選擇一個 Conflict Zone。" />;
  const observations = zone.observations || [];
  const ttcEvents = zone.ttc_events || [];
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="shrink-0 border-b border-border px-3 py-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2"><MapPinned className="h-4 w-4 text-cyan-600" /><h4 className="font-mono text-sm font-bold">Zone {zone.zone_number}</h4></div>
        <span className={cn("rounded-full px-2 py-0.5 text-[10px] font-semibold", STATUS_STYLES[zone.measurement_status] || STATUS_STYLES.precision_unvalidated)}>{STATUS_LABELS[zone.measurement_status] || zone.measurement_status}</span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
        <span>類型 <strong className="text-foreground">{GEOMETRY_LABELS[zone.geometry_kind] || zone.geometry_kind}</strong></span>
        <span>配對支持 <strong className="text-foreground">{zone.support_pair_count}</strong></span>
        <span>座標 <strong className="font-mono text-foreground">({fixed(zone.aerial_x, 2)}, {fixed(zone.aerial_y, 2)}) m</strong></span>
        <span>精度包絡 <strong className="font-mono text-foreground">{fixed(zone.precision_radius_m)} m</strong></span>
      </div>
    </div>
    {ttcEvents.length > 0 && <div className="shrink-0 border-b border-border bg-rose-50/70 px-3 py-2">
      <div className="mb-1 text-[10px] font-semibold text-rose-800">正式 TTC-linked event</div>
      {ttcEvents.map((event) => <button key={event.id} type="button" onClick={() => onOpenConflict?.(event.id)} className="flex w-full items-center justify-between rounded-md border border-rose-200 bg-white px-2 py-1.5 text-left text-[10px] hover:bg-rose-50">
        <span><strong className="font-mono text-rose-700">{eventLabel(event.id)}</strong><span className="ml-2 text-muted-foreground">{formatTime(event.critical_time_seconds)}</span></span>
        <span className="inline-flex items-center gap-1 font-mono font-semibold">TTC {fixed(event.ttc_seconds)} s <ExternalLink className="h-3 w-3" /></span>
      </button>)}
    </div>}
    <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2">
      <div className="mb-1.5 text-[10px] font-semibold">配對觀測證據（{observations.length}）</div>
      <div className="space-y-1.5">
        {observations.map((observation) => <div key={observation.id} className="rounded-lg border border-border bg-secondary/30 px-2 py-1.5 text-[10px]">
          <div className="flex items-center justify-between"><strong className="font-mono">{vehicleLabel(observation.vehicle_1_id)} / {vehicleLabel(observation.vehicle_2_id)}</strong><span>{observation.exact_path_intersection ? "路徑相交" : `路徑差 ${fixed(observation.path_separation_m)} m`}</span></div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-muted-foreground"><span>到達差 {fixed(observation.arrival_time_gap_seconds)} s</span><span>夾角 {fixed(observation.segment_angle_degrees, 1)}°</span><span>位置 ({fixed(observation.aerial_x, 2)}, {fixed(observation.aerial_y, 2)})</span></div>
        </div>)}
      </div>
    </div>
  </div>;
}

function ZoneTable({ data, loading, error, selectedId, onSelect, offset, page, pages, onOffsetChange }) {
  const total = data?.total || 0;
  return <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-10 shrink-0 items-center justify-between border-b border-border px-3"><div><span className="text-xs font-bold">Conflict Zones</span><span className="ml-2 text-[10px] text-muted-foreground">{total} 個符合條件</span></div><span className="font-mono text-[10px] text-muted-foreground">{page} / {pages}</span></div>
    <div className="min-h-0 flex-1 overflow-y-auto">
      {loading && <TableState>載入資料庫資料…</TableState>}
      {error && <TableState error>{error}</TableState>}
      {!loading && !error && !data?.items?.length && <TableState>目前條件沒有 Conflict Zone</TableState>}
      {!loading && !error && data?.items?.length > 0 && <table className="w-full table-fixed text-[11px]">
        <thead className="sticky top-0 bg-secondary/90 text-muted-foreground"><tr>{[["Zone", "w-[10%]"], ["類型", "w-[18%]"], ["量測狀態", "w-[16%]"], ["支持配對", "w-[13%]"], ["正式 TTC", "w-[13%]"], ["代表位置", "w-[18%]"], ["精度包絡", "w-[12%]"]].map(([label, width]) => <th key={label} className={cn("h-8 px-3 text-left font-medium", width)}>{label}</th>)}</tr></thead>
        <tbody>{data.items.map((zone) => <tr key={zone.id} onClick={() => onSelect(zone.id)} className={cn("h-9 cursor-pointer border-t border-border hover:bg-muted/45", selectedId === zone.id && "bg-cyan-50 ring-1 ring-inset ring-cyan-300")}>
          <td className="px-3 font-mono font-bold text-cyan-700">Z{zone.zone_number}</td>
          <td className="truncate px-3">{GEOMETRY_LABELS[zone.geometry_kind] || zone.geometry_kind}</td>
          <td className="px-3"><span className={cn("rounded-full px-1.5 py-0.5 text-[9px] font-semibold", STATUS_STYLES[zone.measurement_status] || STATUS_STYLES.precision_unvalidated)}>{STATUS_LABELS[zone.measurement_status] || zone.measurement_status}</span></td>
          <td className="px-3 font-mono">{zone.support_pair_count}</td>
          <td className="px-3 font-mono">{zone.ttc_events?.length || 0}</td>
          <td className="truncate px-3 font-mono">({fixed(zone.aerial_x, 2)}, {fixed(zone.aerial_y, 2)})</td>
          <td className="px-3 font-mono">{fixed(zone.precision_radius_m)} m</td>
        </tr>)}</tbody>
      </table>}
    </div>
    <div className="flex h-9 shrink-0 items-center justify-between border-t border-border px-2 text-[10px]"><button type="button" disabled={offset === 0} onClick={() => onOffsetChange(Math.max(0, offset - PAGE_SIZE))} className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 disabled:opacity-40"><ChevronLeft className="h-3 w-3" />上一頁</button><button type="button" disabled={offset + PAGE_SIZE >= total} onClick={() => onOffsetChange(offset + PAGE_SIZE)} className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 disabled:opacity-40">下一頁<ChevronRight className="h-3 w-3" /></button></div>
  </div>;
}

function PanelState({ message, error = false }) {
  return <div className={cn("flex min-h-0 items-center justify-center rounded-xl border border-border bg-card px-4 text-sm text-muted-foreground shadow-soft", error && "border-red-200 text-red-700")}>{message}</div>;
}

function TableState({ children, error = false }) {
  return <div className={cn("flex h-full min-h-24 items-center justify-center text-xs text-muted-foreground", error && "text-red-700")}>{children}</div>;
}

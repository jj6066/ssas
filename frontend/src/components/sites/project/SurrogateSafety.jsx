import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Filter,
  RotateCcw,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "@/api/client";
import PngExportButton from "@/components/ui/PngExportButton";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 5;
const METRICS = {
  TTC: { name: "碰撞時間", english: "Time to Collision", group: "時間裕度", defaultOperator: "gt", defaultThreshold: "0.5" },
  PET: { name: "後侵入時間", english: "Post-Encroachment Time", group: "時間裕度", defaultOperator: "lt" },
  PPET: { name: "預測後侵入時間", english: "Predictive Post-Encroachment Time", group: "時間裕度", defaultOperator: "lt" },
  TGAP: { name: "時間車頭距", english: "Time Gap", group: "時間裕度", defaultOperator: "lt" },
  SGAP: { name: "空間間距", english: "Space Gap", group: "空間間距", defaultOperator: "lt" },
  DRAC: { name: "避免碰撞所需減速度", english: "Deceleration Rate to Avoid a Crash", group: "制動需求", defaultOperator: "gt" },
  MDRAC: { name: "修正避撞所需減速度", english: "Modified Deceleration Rate to Avoid a Crash", group: "制動需求", defaultOperator: "gt", research: true },
  BR: { name: "煞車率", english: "Brake Rate", group: "制動需求", defaultOperator: "gt" },
};
const METRIC_GROUPS = ["時間裕度", "空間間距", "制動需求"];
const OPERATORS = [
  { value: "lt", label: "小於 <" },
  { value: "lte", label: "小於等於 ≤" },
  { value: "gt", label: "大於 >" },
  { value: "gte", label: "大於等於 ≥" },
];
const QA_OPTIONS = [
  ["", "全部 QA"],
  ["pending", "待審查"],
  ["needs_review", "需複核"],
  ["approved", "已核准"],
  ["rejected", "已排除"],
];
const TYPE_OPTIONS = [
  ["", "全部事件類型"],
  ["rear_end", "追撞型"],
  ["lane_change", "變換車道型"],
];

const isNumericValue = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
const fixed = (value, digits = 3) => isNumericValue(value) ? Number(value).toFixed(digits) : "—";
const shortId = (id) => id ? `CF-${String(id).slice(0, 8).toUpperCase()}` : "—";
const vehicleLabel = (value) => `V${String(value).padStart(4, "0")}`;
const formatTime = (seconds) => {
  if (!isNumericValue(seconds)) return "—";
  const value = Math.max(0, Number(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const remainder = (value % 60).toFixed(3).padStart(6, "0");
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${remainder}`;
};
const encounterLabel = (value) => value === "rear_end" ? "追撞型" : value === "lane_change" ? "變換車道型" : value || "未分類";
const applicabilityLabel = (value) => ({
  computed: "已計算",
  overlapping_occupancy: "占用時間重疊",
  predicted_occupancy_overlap: "預測占用重疊",
  insufficient_prediction: "預測資料不足",
  insufficient_trajectory: "軌跡資料不足",
  geometry_invalid: "未通過幾何",
  missing_participant: "車輛資料不足",
  missing_vehicle_length: "車長資料不足",
  missing_observed_arrival: "缺少觀測到達時間",
}[value] || "已計算");

export default function SurrogateSafety({ project, onOpenConflict }) {
  const [metricCode, setMetricCode] = useState("TTC");
  const [operator, setOperator] = useState(METRICS.TTC.defaultOperator);
  const [threshold, setThreshold] = useState(METRICS.TTC.defaultThreshold);
  const [qaStatus, setQaStatus] = useState("");
  const [encounterType, setEncounterType] = useState("");
  const [applied, setApplied] = useState({ operator: METRICS.TTC.defaultOperator, threshold: METRICS.TTC.defaultThreshold, qaStatus: "", encounterType: "" });
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState({ data: null, loading: true, error: "" });
  const [selectedEventId, setSelectedEventId] = useState(null);
  const [eventDetail, setEventDetail] = useState({ data: null, loading: false, error: "" });
  const chartRef = useRef(null);

  useEffect(() => {
    if (!project?.run) return;
    let active = true;
    setResult((value) => ({ ...value, loading: true, error: "" }));
    const params = new URLSearchParams({ metric_code: metricCode, limit: String(PAGE_SIZE), offset: String(offset) });
    if (applied.threshold !== "") {
      params.set("operator", applied.operator);
      params.set("threshold", applied.threshold);
    }
    if (applied.qaStatus) params.set("qa_status", applied.qaStatus);
    if (applied.encounterType) params.set("encounter_type", applied.encounterType);
    api.request(`/api/runs/${project.run}/surrogate-safety?${params}`).then((data) => {
      if (!active) return;
      setResult({ data, loading: false, error: "" });
      setSelectedEventId((current) => current && data.records.some((record) => record.id === current) ? current : data.records[0]?.id || null);
    }).catch((error) => {
      if (active) setResult({ data: null, loading: false, error: error.message || "無法載入替代安全指標" });
    });
    return () => { active = false; };
  }, [applied, metricCode, offset, project?.run]);

  useEffect(() => {
    if (!project?.run || !selectedEventId) {
      setEventDetail({ data: null, loading: false, error: "" });
      return;
    }
    let active = true;
    setEventDetail({ data: null, loading: true, error: "" });
    api.request(`/api/runs/${project.run}/conflicts/${selectedEventId}`).then((data) => {
      if (active) setEventDetail({ data, loading: false, error: "" });
    }).catch((error) => {
      if (active) setEventDetail({ data: null, loading: false, error: error.message || "無法載入事件說明" });
    });
    return () => { active = false; };
  }, [project?.run, selectedEventId]);

  const data = result.data;
  const metric = data?.metric;
  const summary = data?.summary || {};
  const total = data?.total || 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const histogram = useMemo(() => (data?.histogram || []).map((bin, index) => ({
    ...bin,
    index: index + 1,
    label: bin.lower === bin.upper ? fixed(bin.lower, 2) : `${fixed(bin.lower, 2)}–${fixed(bin.upper, 2)}`,
  })), [data?.histogram]);
  const selectedRecord = data?.records?.find((record) => record.id === selectedEventId) || null;
  if (!project?.run) return <FixedState message="這支影片尚未建立分析 Run。" />;

  const selectMetric = (code) => {
    const nextOperator = METRICS[code]?.defaultOperator || "lt";
    const nextThreshold = METRICS[code]?.defaultThreshold || "";
    setMetricCode(code);
    setOperator(nextOperator);
    setThreshold(nextThreshold);
    setApplied((value) => ({ ...value, operator: nextThreshold ? nextOperator : "", threshold: nextThreshold }));
    setOffset(0);
    setSelectedEventId(null);
  };
  const applyFilters = () => {
    setApplied({ operator, threshold: threshold.trim(), qaStatus, encounterType });
    setOffset(0);
  };
  const resetFilters = () => {
    const nextOperator = METRICS[metricCode]?.defaultOperator || "lt";
    const nextThreshold = METRICS[metricCode]?.defaultThreshold || "";
    setOperator(nextOperator);
    setThreshold(nextThreshold);
    setQaStatus("");
    setEncounterType("");
    setApplied({ operator: nextThreshold ? nextOperator : "", threshold: nextThreshold, qaStatus: "", encounterType: "" });
    setOffset(0);
  };

  return (
    <div className="flex h-[calc(100dvh-110px)] flex-col gap-3 overflow-hidden">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 rounded-xl border border-border bg-card px-3 shadow-soft">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="font-display text-base font-bold">替代安全指標</h3>
            {data?.analysis && <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">Conflict Analysis v{data.analysis.version}</span>}
            {metric?.research_only && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">研究指標</span>}
          </div>
          <p className="truncate text-[10px] text-muted-foreground">8 項 Surrogate Safety Measures（SSMs）事件值、分布、公式版本與品質狀態。</p>
        </div>
      </header>

      <section className="flex h-12 shrink-0 items-center gap-2 rounded-xl border border-border bg-card px-2.5 shadow-soft">
        <Filter className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <select value={metricCode} onChange={(event) => selectMetric(event.target.value)} aria-label="分析指標" className="h-8 min-w-[275px] rounded-lg border border-border bg-background px-2 text-xs font-semibold">
          {METRIC_GROUPS.map((group) => (
            <optgroup key={group} label={group}>
              {Object.entries(METRICS).filter(([, item]) => item.group === group).map(([code, item]) => (
                <option key={code} value={code}>{code}｜{item.name}{item.research ? "（研究）" : ""}</option>
              ))}
            </optgroup>
          ))}
        </select>
        <select value={operator} onChange={(event) => setOperator(event.target.value)} aria-label="比較方式" className="h-8 w-28 rounded-lg border border-border bg-background px-2 text-xs">{OPERATORS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select>
        <div className="flex h-8 w-36 items-center rounded-lg border border-border bg-background px-2">
          <input value={threshold} onChange={(event) => setThreshold(event.target.value)} onKeyDown={(event) => event.key === "Enter" && applyFilters()} type="number" step="any" min="0" placeholder="全部數值" aria-label="查詢門檻" className="min-w-0 flex-1 bg-transparent text-xs outline-none" />
          <span className="shrink-0 text-[10px] text-muted-foreground">{metric?.unit || ""}</span>
        </div>
        <select value={encounterType} onChange={(event) => setEncounterType(event.target.value)} aria-label="事件類型" className="h-8 w-32 rounded-lg border border-border bg-background px-2 text-xs">{TYPE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <select value={qaStatus} onChange={(event) => setQaStatus(event.target.value)} aria-label="QA 狀態" className="h-8 w-28 rounded-lg border border-border bg-background px-2 text-xs">{QA_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <button type="button" onClick={applyFilters} className="h-8 rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground">套用</button>
        <button type="button" onClick={resetFilters} className="flex h-8 w-8 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted" aria-label="重設條件" title="重設條件"><RotateCcw className="h-3.5 w-3.5" /></button>
      </section>

      <div className="grid min-h-0 flex-1 grid-rows-[minmax(388px,1.3fr)_minmax(275px,.7fr)] gap-3">
        <section className="grid min-h-0 grid-cols-[minmax(0,1.55fr)_minmax(330px,.85fr)] gap-3">
          <div ref={chartRef} className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
            <div className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-border px-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2"><span className="font-mono text-base font-bold text-accent">{metricCode}</span><span className="truncate text-xs font-semibold">{METRICS[metricCode]?.name}</span></div>
                <p className="mt-0.5 truncate text-[10px] text-muted-foreground">{METRICS[metricCode]?.english} · {applied.threshold !== "" ? `目前查詢 ${OPERATORS.find((item) => item.value === applied.operator)?.label || applied.operator} ${applied.threshold} ${metric?.unit || ""}` : metric?.danger_direction === "lower" ? "數值越低，時間／空間裕度越少" : "數值越高，制動需求越大"}</p>
              </div>
              <div className="flex items-center gap-1.5">
                <SummaryBadge label="候選事件" value={summary.total_events} accent />
                <SummaryBadge label="有數值" value={summary.available_values} />
                <SummaryBadge label="不可計算" value={summary.unavailable_values} muted />
                {applied.threshold !== "" && <SummaryBadge label="符合門檻" value={summary.matched_records} accent />}
                <SummaryBadge label="最小" value={formatValue(summary.minimum, metric?.unit)} />
                <SummaryBadge label="中位" value={formatValue(summary.median, metric?.unit)} />
                <SummaryBadge label="最大" value={formatValue(summary.maximum, metric?.unit)} />
                <PngExportButton targetRef={chartRef} filename={`${metricCode}-distribution`} />
              </div>
            </div>
            <div className="min-h-0 flex-1 px-2 pb-1 pt-2">
              {result.loading && <ChartState>載入資料庫資料…</ChartState>}
              {result.error && <ChartState error>{result.error}</ChartState>}
              {!result.loading && !result.error && histogram.length === 0 && <ChartState>目前條件沒有可計算資料</ChartState>}
              {!result.loading && !result.error && histogram.length > 0 && (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={histogram} margin={{ top: 8, right: 14, left: -14, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
                    <XAxis dataKey="label" tick={{ fontSize: 9 }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 9 }} axisLine={false} tickLine={false} />
                    <Tooltip formatter={(value) => [`${value} 筆`, "紀錄"]} labelFormatter={(label) => `${metricCode} ${label} ${metric?.unit || ""}`} />
                    <Bar dataKey="count" radius={[4, 4, 0, 0]}>{histogram.map((bin) => <Cell key={bin.index} fill={metricCode === "MDRAC" ? "#d97706" : "#0e7490"} />)}</Bar>
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          </div>

          <EventDescriptionPanel
            detail={eventDetail.data}
            record={selectedRecord}
            loading={eventDetail.loading}
            error={eventDetail.error}
            metricCode={metricCode}
            onOpenConflict={onOpenConflict}
          />
        </section>

        <section className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
          <div className="flex h-11 shrink-0 items-center justify-between border-b border-border px-3">
            <div><span className="text-xs font-bold">事件指標紀錄</span><span className="ml-2 text-[10px] text-muted-foreground">依 {metric?.danger_direction === "lower" ? "數值由小到大" : "數值由大到小"}排序</span></div>
            <span className="font-mono text-[10px] text-muted-foreground">{total} 筆 · {page}/{pages} 頁</span>
          </div>
          <div className="min-h-0 flex-1">
            {result.loading && <TableState>載入紀錄中…</TableState>}
            {result.error && <TableState error>{result.error}</TableState>}
            {!result.loading && !result.error && !data?.records?.length && <TableState>目前條件沒有紀錄</TableState>}
            {!result.loading && !result.error && data?.records?.length > 0 && (
              <table className="w-full table-fixed text-[11px]">
                <thead className="bg-secondary/55 text-muted-foreground"><tr>{[["事件", "w-[15%]"], ["臨界時間", "w-[14%]"], ["車輛", "w-[18%]"], ["類型", "w-[12%]"], [metricCode, "w-[13%]"], ["車道", "w-[11%]"], ["資料品質", "w-[10%]"], ["查閱", "w-[7%]"]].map(([label, width]) => <th key={label} className={cn("h-7 px-2 text-left font-medium", width)}>{label}</th>)}</tr></thead>
                <tbody>{data.records.map((record) => (
                  <tr key={record.id} onClick={() => setSelectedEventId(record.id)} className={cn("h-8 cursor-pointer border-t border-border hover:bg-muted/40", selectedEventId === record.id && "bg-accent/10 ring-1 ring-inset ring-accent/30")}>
                    <td className="truncate px-2 font-mono font-bold text-accent">{shortId(record.id)}</td>
                    <td className="truncate px-2 font-mono">{formatTime(record.critical_time_seconds)}</td>
                    <td className="truncate px-2">{(record.participants || []).map((item) => vehicleLabel(item.vehicle_id)).join(" / ") || "—"}</td>
                    <td className="truncate px-2">{encounterLabel(record.encounter_type)}</td>
                    <td className={cn("truncate px-2 font-mono font-semibold", record.applicability?.includes("overlap") && "text-red-700")} title={record.applicability ? applicabilityLabel(record.applicability) : undefined}>{formatMetricRecord(record, metric?.unit)}</td>
                    <td className="truncate px-2">{(record.lane_ids || []).join("、") || "—"}</td>
                    <td className="truncate px-2" title={(record.quality_flags || []).join("、")}>{record.applicability ? applicabilityLabel(record.applicability) : record.quality_flags?.length ? "有旗標" : qaLabel(record.qa_status)}</td>
                    <td className="px-2"><button type="button" onClick={(event) => { event.stopPropagation(); onOpenConflict?.(record.id); }} className="flex h-7 w-7 items-center justify-center rounded-md border border-border text-accent hover:bg-accent/10" aria-label={`查看 ${shortId(record.id)} 影像證據`} title="查看影像證據"><ExternalLink className="h-3.5 w-3.5" /></button></td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </div>
          <div className="flex h-8 shrink-0 items-center justify-between border-t border-border py-0 pl-2 pr-16">
            <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} className="flex items-center gap-1 rounded px-2 py-1 text-[10px] hover:bg-muted disabled:opacity-30"><ChevronLeft className="h-3 w-3" />上一頁</button>
            <span className="font-mono text-[10px] text-muted-foreground">第 {page} / {pages} 頁</span>
            <button type="button" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)} className="flex items-center gap-1 rounded px-2 py-1 text-[10px] hover:bg-muted disabled:opacity-30">下一頁<ChevronRight className="h-3 w-3" /></button>
          </div>
        </section>
      </div>
    </div>
  );
}

function EventDescriptionPanel({ detail, record, loading, error, metricCode, onOpenConflict }) {
  const event = detail?.event || record;
  const description = record?.calculation_description
    ?? detail?.event?.metrics?.[metricCode]?.calculation_description
    ?? "";
  return <aside className="self-start overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <div className="flex h-11 items-center justify-between gap-2 border-b border-border px-3">
      <div className="min-w-0">
        <div className="flex items-center gap-1.5"><span className="text-sm font-bold">事件說明</span><span className="text-[11px] text-muted-foreground">{metricCode} 判讀說明</span></div>
        <p className="truncate font-mono text-[10px] text-muted-foreground">{event ? `${shortId(event.id)} · ${formatTime(event.critical_time_seconds)}` : "請點選下方候選事件"}</p>
      </div>
      {event && <button type="button" onClick={() => onOpenConflict?.(event.id)} className="shrink-0 text-[9px] font-semibold text-accent hover:underline">查閱事件</button>}
    </div>
    <div className="p-2.5">
      {loading && !record && <div className="flex h-[310px] items-center justify-center text-xs text-muted-foreground">載入事件說明…</div>}
      {error && !record && <div className="flex h-[310px] items-center justify-center text-xs text-red-700">{error}</div>}
      {!record && !loading && !error && !event && <div className="flex h-[310px] items-center justify-center text-xs text-muted-foreground">請點選下方一筆候選事件</div>}
      {event && <textarea value={description || `目前沒有 ${metricCode} 的計算說明。`} rows={8} readOnly aria-label={`${metricCode} 事件計算說明`} className="block w-full resize-none rounded-lg border border-border bg-secondary/20 px-3 py-3 font-sans text-[15px] leading-[26px] text-foreground outline-none" />}
    </div>
  </aside>;
}

function SummaryBadge({ label, value, muted, accent }) {
  return <div className={cn("min-w-[64px] rounded-md bg-secondary px-2 py-1", muted && "bg-slate-100", accent && "bg-cyan-50")}><span className="block text-[8px] text-muted-foreground">{label}</span><strong className={cn("block truncate font-mono text-[10px]", accent && "text-accent")}>{value ?? "—"}</strong></div>;
}
function ChartState({ children, error }) { return <div className={cn("flex h-full items-center justify-center text-xs text-muted-foreground", error && "text-red-700")}>{children}</div>; }
function TableState({ children, error }) { return <div className={cn("flex h-full items-center justify-center text-xs text-muted-foreground", error && "text-red-700")}>{children}</div>; }
function FixedState({ message }) { return <div className="flex h-[calc(100dvh-110px)] items-center justify-center rounded-xl border border-border bg-card text-sm text-muted-foreground">{message}</div>; }
function formatValue(value, unit) { return isNumericValue(value) ? `${fixed(value)}${unit ? ` ${unit}` : ""}` : "—"; }
function formatMetricRecord(record, unit) {
  if (!isNumericValue(record?.value)) {
    if (record?.applicability) return applicabilityLabel(record.applicability);
    if ((record?.quality_flags || []).some((flag) => String(flag).includes("undefined_at_or_below_prt"))) return "TTC ≤ PRT，不可計算";
    return "資料不足";
  }
  const value = formatValue(record.value, unit);
  if (record.applicability === "overlapping_occupancy") return `${value} · 占用重疊`;
  if (record.applicability === "predicted_occupancy_overlap") return `${value} · 預測重疊`;
  return value;
}
function qaLabel(value) { return value === "approved" ? "已核准" : value === "rejected" ? "已排除" : value === "needs_review" ? "需複核" : "待審查"; }

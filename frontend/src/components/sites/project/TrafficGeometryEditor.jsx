import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Check, Loader2, MapPinned, MousePointer2, Save, X } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

import BirdEyeBackgroundSelector from "./BirdEyeBackgroundSelector";

const TOOLS = [
  { key: "counting", label: "正式偵測線", type: "line", color: "#22c55e" },
  { key: "entry", label: "入口線", type: "line", color: "#38bdf8" },
  { key: "exit", label: "出口線", type: "line", color: "#f59e0b" },
  { key: "spatial", label: "分析區域", type: "polygon", color: "#f472b6" },
];
const DIRECTION_OPTIONS = [
  ["both", "雙向"], ["up", "上行（lb–rb → lt–rt）"], ["down", "下行（lt–rt → lb–rb）"],
];
const toolMeta = (key) => TOOLS.find((item) => item.key === key) || TOOLS[0];
const pointString = (points, grid) => points.map((point) => `${point[0] / grid},${point[1] / grid}`).join(" ");

const parametersFromResponse = (parameters = {}) => ({
  hard_braking_threshold_mps2: parameters.hard_braking_threshold_mps2 ?? -3,
  hard_acceleration_threshold_mps2: parameters.hard_acceleration_threshold_mps2 ?? 3,
  stop_speed_mps: parameters.stop_speed_mps ?? "",
  minimum_stop_seconds: parameters.minimum_stop_seconds ?? "",
  stop_maximum_gap_seconds: parameters.stop_maximum_gap_seconds ?? "",
  resume_speed_mps: parameters.resume_speed_mps ?? "",
  minimum_resume_seconds: parameters.minimum_resume_seconds ?? "",
  free_flow_speed_kmh: parameters.free_flow_speed_kmh ?? "",
});

function normalizedPoint(point) {
  if (Array.isArray(point)) return [Number(point[0]), Number(point[1])];
  return [Number(point.x), Number(point.y)];
}

export default function TrafficGeometryEditor({ open, onOpenChange, project, site, onSaved = () => {} }) {
  const [state, setState] = useState({ loading: false, saving: false, error: "", success: "" });
  const [geometry, setGeometry] = useState(null);
  const [tool, setTool] = useState("counting");
  const [direction, setDirection] = useState("both");
  const [draft, setDraft] = useState([]);
  const [lanes, setLanes] = useState([]);
  const [lines, setLines] = useState([]);
  const [areas, setAreas] = useState([]);
  const labels = { up: "上行", down: "下行" };
  const [parameters, setParameters] = useState({
    hard_braking_threshold_mps2: -3,
    hard_acceleration_threshold_mps2: 3,
    stop_speed_mps: "",
    minimum_stop_seconds: "",
    stop_maximum_gap_seconds: "",
    resume_speed_mps: "",
    minimum_resume_seconds: "",
    free_flow_speed_kmh: "",
  });

  useEffect(() => {
    if (!open || !site?.id || !project?.calibrationId) return;
    let active = true;
    setState({ loading: true, saving: false, error: "", success: "" });
    api.request(`/api/sites/${site.id}/traffic-geometry?calibration_id=${project.calibrationId}`)
      .then((data) => {
        if (!active) return;
        setGeometry(data);
        setLines((data.detection_lines || []).map((line) => ({ ...line, points: line.points.map(normalizedPoint) })));
        setLanes((data.lanes || []).map((lane) => ({ ...lane, polygon: lane.polygon.map(normalizedPoint) })));
        setAreas((data.areas || []).map((area) => ({ ...area, polygon: area.polygon.map(normalizedPoint) })));
        setParameters(parametersFromResponse(data.parameters));
        setState({ loading: false, saving: false, error: "", success: "" });
      })
      .catch((error) => { if (active) setState({ loading: false, saving: false, error: error.message || "無法載入幾何設定", success: "" }); });
    return () => { active = false; };
  }, [open, project?.calibrationId, site?.id]);

  const width = Number(geometry?.aerial_grid_width || 0);
  const height = Number(geometry?.aerial_grid_height || 0);
  const grid = Number(geometry?.grid_meters || 0.03);
  const selectedTool = toolMeta(tool);
  const canFinish = selectedTool.type === "polygon" && draft.length >= 3;
  const mapReady = Boolean(project?.aerialmapUrl && width && height && grid);

  const addPoint = (event) => {
    if (!mapReady) return;
    const rectangle = event.currentTarget.getBoundingClientRect();
    const point = [
      Math.max(0, Math.min(width, (event.clientX - rectangle.left) / rectangle.width * width)) * grid,
      Math.max(0, Math.min(height, (event.clientY - rectangle.top) / rectangle.height * height)) * grid,
    ];
    const next = [...draft, point];
    if (selectedTool.type === "line" && next.length === 2) {
      setLines((current) => [...current, {
        key: `${tool}_${Date.now()}`,
        name: `${selectedTool.label} ${current.filter((item) => item.type === tool).length + 1}`,
        type: tool,
        direction,
        points: next,
      }]);
      setDraft([]);
    } else {
      setDraft(next);
    }
  };

  const finishPolygon = () => {
    if (!canFinish) return;
    setAreas((current) => [...current, { key: `area_${Date.now()}`, name: `${site?.name || "路段"}分析區`, type: "spatial", polygon: draft }]);
    setDraft([]);
  };

  const save = async () => {
    if (draft.length) {
      setState((current) => ({ ...current, error: "請先完成或取消正在繪製的幾何。", success: "" }));
      return;
    }
    const freeFlowSpeed = parameters.free_flow_speed_kmh === "" ? null : Number(parameters.free_flow_speed_kmh);
    setState((current) => ({ ...current, saving: true, error: "", success: "" }));
    try {
      const result = await api.request(`/api/sites/${site.id}/traffic-geometry`, {
        method: "PUT",
        body: JSON.stringify({
          calibration_id: project.calibrationId,
          name: `${site?.name || "路段"}觀測窗口`,
          direction_labels: labels,
          detection_lines: lines.map((line) => ({ ...line, points: line.points.map(([x, y]) => ({ x, y })) })),
          areas: areas.map((area) => ({ ...area, polygon: area.polygon.map(([x, y]) => ({ x, y })) })),
          parameters: {
            hard_braking_threshold_mps2: Number(parameters.hard_braking_threshold_mps2),
            hard_acceleration_threshold_mps2: Number(parameters.hard_acceleration_threshold_mps2),
            stop_speed_mps: optionalNumber(parameters.stop_speed_mps),
            minimum_stop_seconds: optionalNumber(parameters.minimum_stop_seconds),
            stop_maximum_gap_seconds: optionalNumber(parameters.stop_maximum_gap_seconds),
            resume_speed_mps: optionalNumber(parameters.resume_speed_mps),
            minimum_resume_seconds: optionalNumber(parameters.minimum_resume_seconds),
            free_flow_speed_kmh: freeFlowSpeed,
          },
        }),
      });
      setGeometry(result);
      setLines((result.detection_lines || []).map((line) => ({ ...line, points: line.points.map(normalizedPoint) })));
      setLanes((result.lanes || []).map((lane) => ({ ...lane, polygon: lane.polygon.map(normalizedPoint) })));
      setAreas((result.areas || []).map((area) => ({ ...area, polygon: area.polygon.map(normalizedPoint) })));
      setParameters(parametersFromResponse(result.parameters));
      const recalculation = result.recalculation || {};
      const success = recalculation.status === "queued"
        ? `觀測窗口已儲存，已排入 ${recalculation.run_count || 0} 個分析工作。`
        : "觀測窗口已儲存；五個停走參數完整後，儲存時會自動重新計算。";
      setState({ loading: false, saving: false, error: "", success });
      onSaved?.(result);
    } catch (error) {
      setState({ loading: false, saving: false, error: error.message || "無法儲存幾何設定", success: "" });
    }
  };

  const shapes = useMemo(() => ({ lanes, lines, areas }), [areas, lanes, lines]);

  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="max-h-[94vh] max-w-6xl overflow-y-auto p-0">
      <DialogHeader className="border-b border-border px-5 py-4 pr-12"><DialogTitle className="font-display text-xl">鳥瞰圖觀測窗口設定</DialogTitle><p className="text-xs leading-5 text-muted-foreground">車道是座標轉換階段建立的固定道路資料；此處只調整入口、出口、計數線、分析區域及分析參數。</p></DialogHeader>
      {state.loading ? <div className="flex items-center justify-center py-24"><Loader2 className="h-8 w-8 animate-spin text-accent" /></div> : <div className="grid min-h-[680px] lg:grid-cols-[320px_1fr]">
        <aside className="space-y-5 border-b border-border p-5 lg:border-b-0 lg:border-r">
          <section><Label className="text-xs">繪製工具</Label><div className="mt-2 grid grid-cols-2 gap-2">{TOOLS.map((item) => <button key={item.key} type="button" onClick={() => { setTool(item.key); setDraft([]); }} className={cn("rounded-lg border px-3 py-2 text-left text-xs font-semibold transition-colors", tool === item.key ? "border-primary bg-primary text-primary-foreground" : "border-border hover:bg-muted")}>{item.label}</button>)}</div></section>
          <section><Label htmlFor="traffic-direction" className="text-xs">套用方向</Label><select id="traffic-direction" value={direction} onChange={(event) => setDirection(event.target.value)} className="mt-2 h-10 w-full rounded-lg border border-input bg-background px-3 text-sm">{DIRECTION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></section>
          <section className="space-y-2"><Label className="text-xs">停走判定（待設定時保持空白）</Label><NumberField label="停止速度上限 m/s" value={parameters.stop_speed_mps} onChange={(value) => setParameters((current) => ({ ...current, stop_speed_mps: value }))} /><NumberField label="最短停止時間 s" value={parameters.minimum_stop_seconds} onChange={(value) => setParameters((current) => ({ ...current, minimum_stop_seconds: value }))} /><NumberField label="停止樣本最大中斷 s" value={parameters.stop_maximum_gap_seconds} onChange={(value) => setParameters((current) => ({ ...current, stop_maximum_gap_seconds: value }))} /><NumberField label="恢復行駛速度 m/s" value={parameters.resume_speed_mps} onChange={(value) => setParameters((current) => ({ ...current, resume_speed_mps: value }))} /><NumberField label="最短恢復時間 s" value={parameters.minimum_resume_seconds} onChange={(value) => setParameters((current) => ({ ...current, minimum_resume_seconds: value }))} /></section>
          <section className="space-y-2"><Label className="text-xs">其他分析參數</Label><NumberField label="急減速 m/s²" value={parameters.hard_braking_threshold_mps2} onChange={(value) => setParameters((current) => ({ ...current, hard_braking_threshold_mps2: value }))} /><NumberField label="急加速 m/s²" value={parameters.hard_acceleration_threshold_mps2} onChange={(value) => setParameters((current) => ({ ...current, hard_acceleration_threshold_mps2: value }))} /><NumberField label="基準速度 km/h" value={parameters.free_flow_speed_kmh} onChange={(value) => setParameters((current) => ({ ...current, free_flow_speed_kmh: value }))} placeholder="未設定" /></section>
          <section className="rounded-lg bg-secondary/50 p-3 text-xs leading-5 text-muted-foreground"><p className="font-semibold text-foreground">目前幾何</p><p className="mt-1">車道 {lanes.length} · 偵測線 {lines.length} · 區域 {areas.length}</p><p>鳥瞰圖 {width || "—"} × {height || "—"} · {grid} m/grid</p></section>
          {state.error && <div className="flex gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{state.error}</div>}
          {state.success && <div className="flex gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800"><Check className="mt-0.5 h-4 w-4 shrink-0" />{state.success}</div>}
          <div className="flex gap-2"><Button className="flex-1" onClick={save} disabled={state.saving || !mapReady}>{state.saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} 儲存</Button><Button variant="outline" onClick={() => onOpenChange(false)}>關閉</Button></div>
        </aside>
        <main className="min-w-0 p-5">
          <BirdEyeBackgroundSelector project={project} />
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2 text-sm"><MousePointer2 className="h-4 w-4 text-accent" /><span>在圖上{selectedTool.type === "line" ? "點兩點" : "逐點圈選範圍"}：<strong>{selectedTool.label}</strong></span></div><div className="flex gap-2">{draft.length > 0 && <Button size="sm" variant="outline" onClick={() => setDraft((current) => current.slice(0, -1))}>復原一點</Button>}{draft.length > 0 && <Button size="sm" variant="ghost" onClick={() => setDraft([])}><X className="h-4 w-4" /> 取消</Button>}{canFinish && <Button size="sm" onClick={finishPolygon}><Check className="h-4 w-4" /> 完成多邊形</Button>}</div></div>
          {!mapReady ? <div className="flex min-h-[560px] flex-col items-center justify-center rounded-xl border-2 border-dashed border-border bg-muted/25 text-center"><MapPinned className="h-10 w-10 text-muted-foreground/40" /><p className="mt-3 text-sm font-semibold">無法載入 v4 鳥瞰圖或尺寸</p><p className="mt-1 text-xs text-muted-foreground">請確認 calibration_aerialmap Artifact 與 calibration grid metadata。</p></div> : <div className="flex min-h-[560px] items-start justify-center overflow-auto rounded-xl border border-border bg-[#E8EEF3] p-3"><div className="relative inline-block"><img src={project.aerialmapUrl} alt={project.birdEyeLabel || "鳥瞰底圖"} className="block max-h-[72vh] max-w-full select-none" draggable={false} /><svg viewBox={`0 0 ${width} ${height}`} onClick={addPoint} className="absolute inset-0 h-full w-full cursor-crosshair" role="img" aria-label="交通幾何繪製圖層">
            {shapes.areas.map((area) => <polygon key={area.key} points={pointString(area.polygon, grid)} fill="#f472b633" stroke="#f472b6" strokeWidth="5" vectorEffect="non-scaling-stroke" />)}
            {shapes.lanes.map((lane) => <polygon key={lane.key} points={pointString(lane.polygon, grid)} fill="#a78bfa26" stroke="#a78bfa" strokeWidth="4" vectorEffect="non-scaling-stroke" />)}
            {shapes.lines.map((line) => <polyline key={line.key} points={pointString(line.points, grid)} fill="none" stroke={toolMeta(line.type).color} strokeWidth="7" vectorEffect="non-scaling-stroke" />)}
            {draft.length > 1 && (selectedTool.type === "polygon" ? <polygon points={pointString(draft, grid)} fill={`${selectedTool.color}33`} stroke={selectedTool.color} strokeWidth="5" vectorEffect="non-scaling-stroke" /> : <polyline points={pointString(draft, grid)} fill="none" stroke={selectedTool.color} strokeWidth="7" vectorEffect="non-scaling-stroke" />)}
            {draft.map((point, index) => <circle key={index} cx={point[0] / grid} cy={point[1] / grid} r="8" fill="white" stroke={selectedTool.color} strokeWidth="4" vectorEffect="non-scaling-stroke" />)}
          </svg></div></div>}
        </main>
      </div>}
    </DialogContent>
  </Dialog>;
}

function NumberField({ label, value, onChange, placeholder = "" }) {
  return <label className="grid grid-cols-[1fr_92px] items-center gap-2 text-xs text-muted-foreground"><span>{label}</span><Input type="number" step="0.1" value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} className="h-8 text-right text-foreground" /></label>;
}

function optionalNumber(value) {
  return value === "" || value == null ? null : Number(value);
}

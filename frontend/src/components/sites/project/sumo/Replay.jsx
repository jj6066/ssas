import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Maximize2, Minimize2, RotateCcw, ZoomIn, ZoomOut } from 'lucide-react';
import { getTrajectoryWindow, sumoError } from '@/api/sumoSimulation';
import { afterTime, indexTracks, positionAt, timeline, isNumber, formatNumber as fmt, vehicleLabel, sceneLabelKeys } from '@/lib/sumoPlayback';
import { control, Notice } from './Shared';

const colors = { observed: '#38bdf8', simulated: '#fb923c' };
export default function Replay({ id, scene, policy, maxWindow, selected, onSelect, seek, onTime }) {
  const range = useMemo(() => timeline(scene), [scene]);
  const [time, setTime] = useState(range.start), [playing, setPlaying] = useState(false), [rate, setRate] = useState(1), [smooth, setSmooth] = useState(true), [mode, setMode] = useState('overlay');
  const [windowData, setWindowData] = useState(null), [error, setError] = useState(''), [retry, setRetry] = useState(0);
  const [view, setView] = useState({ zoom: 1, x: 0, y: 0 });
  const viewerRef = useRef(null), scenesRef = useRef(null);
  const [fullscreen, setFullscreen] = useState(false), [viewerError, setViewerError] = useState('');
  useEffect(() => {
    const change = () => setFullscreen(document.fullscreenElement === viewerRef.current);
    document.addEventListener('fullscreenchange', change);
    return () => document.removeEventListener('fullscreenchange', change);
  }, []);
  const reset = () => setView({ zoom: 1, x: 0, y: 0 });
  const zoomBy = factor => setView(v => ({ ...v, zoom: Math.max(0.5, Math.min(8, v.zoom * factor)) }));
  const toggleFullscreen = async () => {
    setViewerError('');
    try { if (document.fullscreenElement === viewerRef.current) await document.exitFullscreen(); else await viewerRef.current.requestFullscreen(); }
    catch { setViewerError('無法進入全螢幕，請確認瀏覽器允許全螢幕顯示。'); }
  };
  const fitWidth = () => {
    const rect = scenesRef.current?.querySelector('svg')?.getBoundingClientRect();
    const b = scene.coordinate_system.bounds, w = b.max_x - b.min_x, h = b.max_y - b.min_y, pad = Math.max(w, h) * 0.04;
    if (!rect?.width || !rect?.height || !(w > 0 && h > 0)) return;
    setView({ zoom: Math.max(1, Math.min(8, rect.width / Math.min(rect.width, rect.height * (w + 2 * pad) / (h + 2 * pad)))), x: 0, y: 0 });
  };
  const validWindow = isNumber(maxWindow) && maxWindow > 0;
  const chunk = validWindow ? Math.floor((time - range.start) / maxWindow) : 0;
  const radius = validWindow ? Math.max(1, Math.ceil(Math.max(policy.max_observed_gap_s, policy.max_simulated_gap_s) / maxWindow)) : 1;
  useEffect(() => {
    const ac = new AbortController(); setError('');
    if (!validWindow) { setError('缺少軌跡時間窗設定'); return () => ac.abort(); }
    // Adjacent windows provide brackets at chunk boundaries without exceeding API limits.
    const load = async () => {
      const samples = [];
      for (let i = Math.max(0, chunk - radius); i <= chunk + radius; i++) {
        const start = range.start + i * maxWindow;
        if (start > range.end) continue;
        const end = Math.min(start + maxWindow, afterTime(range.end));
        if (end > start) samples.push(...await getTrajectoryWindow(id, start, end, ac.signal));
      }
      ac.signal.throwIfAborted(); setWindowData({ chunk, tracks: indexTracks(samples) });
    };
    load().catch(e => { if (!ac.signal.aborted) setError(sumoError(e)); });
    return () => ac.abort();
  }, [id, chunk, maxWindow, range, validWindow, radius, retry]);
  const ready = windowData?.chunk === chunk && !error;
  useEffect(() => { if (seek) { setTime(Math.max(range.start, Math.min(range.end, seek.time))); setPlaying(false); } }, [seek, range]);
  useEffect(() => { onTime(time); }, [time, onTime]);
  useEffect(() => {
    if (!playing || !ready) return;
    let frame, previous;
    const tick = now => { if (previous != null) setTime(t => Math.min(range.end, t + (now - previous) / 1000 * rate)); previous = now; frame = requestAnimationFrame(tick); };
    frame = requestAnimationFrame(tick); return () => cancelAnimationFrame(frame);
  }, [playing, ready, rate, range.end]);
  useEffect(() => { if (time >= range.end) setPlaying(false); }, [time, range.end]);
  const positions = useMemo(() => ready ? [...windowData.tracks.values()].map(p => positionAt(p, time, smooth, policy)).filter(Boolean) : [], [ready, windowData, time, smooth, policy]);
  const trail = useMemo(() => {
    if (!selected || !ready) return [];
    return ['observed', 'simulated'].map(source => { const points = windowData.tracks.get(`${source}:${selected}`) || []; const now = positionAt(points, time, smooth, policy); return { source, points: now ? points.filter(p => p.segment_id === now.segment_id && p.time_s <= time).slice(-12).concat(now) : [] }; });
  }, [selected, ready, windowData, time, smooth, policy]);
  return <div ref={viewerRef} className={`flex flex-col gap-2 bg-background ${fullscreen ? "h-screen w-screen p-3" : ""}`}><div className="flex flex-wrap items-center gap-2"><select aria-label="回放顯示模式" className={control} value={mode} onChange={e => setMode(e.target.value)}><option value="overlay">疊合比較</option><option value="split">左右同步</option><option value="observed">僅 SSAS 觀測</option><option value="simulated">僅 SUMO 模擬</option></select><label className="text-sm"><input type="checkbox" checked={smooth} onChange={e => setSmooth(e.target.checked)} /> 平滑回放</label><span className="ml-auto text-xs"><span style={{ color: colors.observed }}>● SSAS 觀測</span>　<span style={{ color: colors.simulated }}>● SUMO 模擬</span></span></div>
    <div ref={scenesRef} onDoubleClick={e => { if (e.target instanceof Element && !e.target.closest("button,[data-vehicle]")) toggleFullscreen(); }} className={`relative grid gap-2 ${fullscreen ? "min-h-0 flex-1" : "h-[46vh] min-h-64"} ${mode === 'split' ? 'grid-cols-2' : 'grid-cols-1'}`}>
      {(mode === 'split' ? ['observed', 'simulated'] : [mode]).map(source => <Scene key={source} scene={scene} positions={positions} trail={trail} selected={selected} onSelect={onSelect} source={source} view={view} setView={setView} />)}
      {!ready && <div className="absolute inset-0 flex items-center justify-center bg-slate-950/80 text-white" role="status">{error ? <span>{error} <button className={control} onClick={() => setRetry(x => x + 1)}>重試</button></span> : '載入完整時間窗…'}</div>}
      <div className="absolute bottom-2 right-2 z-20 flex items-center gap-1 rounded-lg border border-white/15 bg-slate-950/85 p-1 text-white shadow-lg backdrop-blur">
        <ViewerControl label="符合寬度" onClick={fitWidth}><span className="text-xs font-bold">↔</span></ViewerControl>
        <ViewerControl label="完整顯示" onClick={reset}><span className="text-xs font-bold">⊡</span></ViewerControl>
        <ViewerControl label="縮小" onClick={() => zoomBy(1 / 1.2)}><ZoomOut className="h-3.5 w-3.5" /></ViewerControl>
        <button type="button" aria-label="重設影像縮放" onClick={reset} className="min-w-12 rounded px-1.5 py-1 text-[10px] font-semibold hover:bg-white/15">{Math.round(view.zoom * 100)}%</button>
        <ViewerControl label="放大" onClick={() => zoomBy(1.2)}><ZoomIn className="h-3.5 w-3.5" /></ViewerControl>
        <ViewerControl label="重設位置" onClick={reset}><RotateCcw className="h-3.5 w-3.5" /></ViewerControl>
        <ViewerControl label={fullscreen ? '離開全螢幕' : '全螢幕'} onClick={toggleFullscreen}>{fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}</ViewerControl>
      </div>
    </div>
    {viewerError && <Notice>{viewerError}</Notice>}
    <div className="flex flex-wrap items-center gap-2"><button className={control} disabled={!ready || range.end <= range.start} onClick={() => { if (time >= range.end) setTime(range.start); setPlaying(x => !x); }}>{playing ? '暫停' : '播放'}</button><select aria-label="播放速度" className={control} value={rate} onChange={e => setRate(Number(e.target.value))}>{[0.25, 0.5, 1, 2, 4].map(n => <option key={n} value={n}>{n}×</option>)}</select><input aria-label="物理時間" className="min-w-24 flex-1" type="range" min={range.start} max={range.end} step="any" value={time} onChange={e => { setTime(Number(e.target.value)); setPlaying(false); }} /><span className="text-xs tabular-nums">{fmt(time)} / {fmt(range.end)} 秒</span></div>
    <p className="text-xs text-muted-foreground">物理時間 · 滾輪縮放／拖曳平移 · 道路為推估幾何；缺車寬時以圓點表示。缺口上限：觀測 {fmt(policy?.max_observed_gap_s)} 秒、模擬 {fmt(policy?.max_simulated_gap_s)} 秒（本次實驗政策）。</p>
  </div>;
}
function ViewerControl({ label, onClick, children }) {
  return <button type="button" onClick={onClick} aria-label={label} title={label} className="rounded p-1.5 hover:bg-white/15">{children}</button>;
}
function Scene({ scene, positions, trail, selected, onSelect, source, view, setView }) {
  const drag = useRef(null), svg = useRef(null);
  const [size, setSize] = useState({ width: 800, height: 400 });
  useEffect(() => { const element = svg.current; if (!element) return; const observer = new ResizeObserver(([entry]) => setSize({ width: entry.contentRect.width, height: entry.contentRect.height })); observer.observe(element); return () => observer.disconnect(); }, []);
  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    const wheel = e => { e.preventDefault(); setView(v => ({ ...v, zoom: Math.max(0.5, Math.min(8, v.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15))) })); };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, [setView]);
  const labelKeys = sceneLabelKeys(positions, source);
  const b = scene.coordinate_system.bounds;
  const width = b.max_x - b.min_x, height = b.max_y - b.min_y;
  if (!(width > 0 && height > 0)) return <Notice>場景範圍無效</Notice>;
  const pad = Math.max(width, height) * 0.04;
  const vw = (width + 2 * pad) / view.zoom, vh = (height + 2 * pad) / view.zoom;
  const x = (b.max_x + b.min_x - vw) / 2 + view.x, y = (b.max_y + b.min_y - vh) / 2 + view.y;
  const unit = Math.max(vw / Math.max(1, size.width), vh / Math.max(1, size.height)) * 12;
  const visible = p => source === 'overlay' || p.source === source;
  const point = e => { const matrix = svg.current?.getScreenCTM(); return matrix ? new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse()) : null; };
  return <div className="relative min-h-0 min-w-0 overflow-hidden rounded-lg bg-slate-950"><span className="absolute left-3 top-2 text-xs text-slate-300">{source === 'observed' ? 'SSAS 觀測' : source === 'simulated' ? 'SUMO 模擬' : '觀測與模擬疊合'}</span><svg ref={svg} aria-label={`${source} 車流場景`} className="h-full w-full touch-none" viewBox={`${x} ${y} ${vw} ${vh}`} onPointerDown={e => { if (e.target instanceof Element && e.target.closest('[data-vehicle]')) return; const p = point(e); if (p) { drag.current = p; e.currentTarget.setPointerCapture(e.pointerId); } }} onPointerMove={e => { if (!drag.current) return; const p = point(e); if (p) setView(v => ({ ...v, x: v.x + drag.current.x - p.x, y: v.y + drag.current.y - p.y })); }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
    {scene.network?.edges?.flatMap(edge => edge.lanes.map(lane => <g key={lane.id}><polyline points={lane.centerline_m.map(p => p.join(',')).join(' ')} fill="none" stroke="#334155" strokeWidth={lane.width_m} /><polyline points={lane.centerline_m.map(p => p.join(',')).join(' ')} fill="none" stroke="#64748b" strokeWidth={unit * 0.08} strokeDasharray={`${unit} ${unit}`} /></g>))}
    <polygon points={scene.observation_region.polygon_m.map(p => p.join(',')).join(' ')} fill="none" stroke="#a5b4fc" strokeWidth={unit * 0.18} strokeDasharray={`${unit} ${unit / 2}`} />
    {trail.filter(visible).map(t => <polyline key={t.source} points={t.points.map(p => `${p.x_m},${p.y_m}`).join(' ')} fill="none" stroke={colors[t.source]} strokeWidth={unit * 0.3} />)}
    {positions.filter(visible).map(p => <g key={`${p.source}:${p.vehicle_id}`} data-vehicle={p.vehicle_id} pointerEvents="bounding-box" role="button" tabIndex={0} aria-label={`${vehicleLabel(p.vehicle_id)} ${p.source === 'observed' ? '觀測' : '模擬'}`} className="cursor-pointer" opacity={selected && selected !== p.vehicle_id ? 0.25 : 1} onClick={() => onSelect(p.vehicle_id)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(p.vehicle_id); } }}>
      <title>{vehicleLabel(p.vehicle_id)} · {p.source} · {fmt(isNumber(p.speed_mps) ? p.speed_mps * 3.6 : null)} km/h{p.interpolated ? '（插值）' : p.held ? '（前筆位置）' : ''}</title>
      {p.length_m > 0 && p.width_m > 0 ? <rect x={p.x_m - p.length_m / 2} y={p.y_m - p.width_m / 2} width={p.length_m} height={p.width_m} rx={Math.min(p.width_m / 5, unit)} fill={colors[p.source]} fillOpacity="0.65" stroke={colors[p.source]} strokeWidth={unit * 0.15} transform={`rotate(${p.heading_rad * 180 / Math.PI} ${p.x_m} ${p.y_m})`} /> : <circle cx={p.x_m} cy={p.y_m} r={unit * 0.5} fill={colors[p.source]} />}
      {labelKeys.has(`${p.source}:${p.vehicle_id}`) && <g data-vehicle-label={p.vehicle_id} transform={`translate(${p.x_m} ${p.y_m - unit * (p.source === 'observed' ? 1.5 : -1.8)})`}><rect x={-unit * Math.max(1.4, vehicleLabel(p.vehicle_id).length * 0.7 + 0.6) / 2} y={-unit * 0.6} width={unit * Math.max(1.4, vehicleLabel(p.vehicle_id).length * 0.7 + 0.6)} height={unit * 1.2} rx={unit * 0.2} fill="#b91c1c" stroke="white" strokeWidth={unit * 0.1} /><text textAnchor="middle" dominantBaseline="central" fill="white" fontSize={unit * 0.9}>{vehicleLabel(p.vehicle_id)}</text></g>}
    </g>)}
  </svg></div>;
}

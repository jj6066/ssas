import React, { useEffect, useMemo, useState } from 'react';
import { artifactLink, getTrajectoryWindow, sumoError } from '@/api/sumoSimulation';
import { trajectoryWindows, afterTime, indexTracks, chartSegments, timeline, sortVehicles, isNumber, formatNumber as fmt, vehicleLabel, arrivalText } from '@/lib/sumoPlayback';
import Replay from './Replay';
import { control, panel, Issues, Notice } from './Shared';

const metricLabels = { entry_delay_s: '進入延遲（秒）', speed_mae_mps: '速度平均絕對誤差（m/s）', position_rmse_m: '位置均方根誤差（m）', observed_travel_time_s: '觀測旅行時間（秒）', simulated_travel_time_s: '模擬旅行時間（秒）', travel_time_delta_s: '旅行時間差（秒）' };
const countLabels = { expected_vehicles: '預期車輛', departed_vehicles: '已出發', arrived_vehicles: '已到達', not_departed_vehicles: '未出發', unfinished_vehicles: '未完成', removed_vehicles: '已移除', teleported_vehicles: 'Teleport 車輛', collision_count: '模擬碰撞事件', paired_vehicles: '可配對車輛', comparable_speed_vehicles: '可比較速度', comparable_travel_time_vehicles: '可比較旅行時間' };
export default function SimulationResults({ detail, cap, scene, comparison, artifacts, vehicles }) {
  const [selected, setSelected] = useState(''), [seek, setSeek] = useState(null), [tab, setTab] = useState('summary');
  const [vehicleQuery, setVehicleQuery] = useState('');
  const select = id => { setSelected(String(id)); setVehicleQuery(vehicleLabel(id)); };
  const searchVehicle = text => {
    setVehicleQuery(text);
    const match = text.trim().match(/^V?(\d+)$/i);
    const id = match ? match[1].replace(/^0+(?=\d)/, '') : '';
    setSelected(vehicles.some(v => String(v.vehicle_id) === id) ? id : '');
  };
  const jump = row => { select(row.vehicle_id); const t = row.observed_first_s ?? row.simulated_first_s; if (isNumber(t)) setSeek({ time: t }); };
  const row = vehicles.find(v => String(v.vehicle_id) === selected);
  const [time, setTime] = useState(timeline(scene).start);
  const warnings = [...new Map([...(detail.warnings || []), ...(scene.warnings || []), ...(comparison.warnings || [])].map(w => [w.code, w])).values()];
  return <div className="space-y-4"><Issues items={warnings.filter(w => w.code !== 'estimated_network')} /><div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_19rem]"><div className={panel}><Replay id={detail.simulation_id} scene={scene} policy={comparison.policy} maxWindow={cap.limits.max_window_s} selected={selected} onSelect={select} seek={seek} onTime={setTime} /></div><aside className={`${panel} space-y-3`}>
    <h3 className="font-semibold">逐車比較</h3><label className="block text-sm">搜尋車號<input aria-label="搜尋車號" list={`sumo-vehicles-${detail.simulation_id}`} className={`${control} mt-1 w-full`} placeholder="輸入車號，如 42" value={vehicleQuery} onChange={e => searchVehicle(e.target.value)} /><datalist id={`sumo-vehicles-${detail.simulation_id}`}>{vehicles.map(v => <option key={v.vehicle_id} value={vehicleLabel(v.vehicle_id)} />)}</datalist></label>
    {row ? <><div className="flex justify-between"><strong>{vehicleLabel(row.vehicle_id)}</strong><button className={control} onClick={() => jump(row)}>跳至出現時間</button></div><p className="text-xs text-muted-foreground">{arrivalText(row.arrival_status)}</p><dl className="space-y-2 text-sm">{[['估計初速', `${fmt(isNumber(row.initial_speed_mps) ? row.initial_speed_mps * 3.6 : null)} km/h`], ['估計取樣時間偏移', `${fmt(row.initial_speed_estimation_offset_s)} 秒`], ['預定進入時間', `${fmt(row.requested_depart_s)} 秒`], ['實際進入時間', `${fmt(row.actual_depart_s)} 秒`], ['進入延遲', `${fmt(row.entry_delay_s)} 秒`], ['觀測／模擬旅行時間', `${fmt(row.observed_travel_time_s)} / ${fmt(row.simulated_travel_time_s)} 秒`], ['位置／速度覆蓋率', `${fmt(isNumber(row.position_coverage) ? row.position_coverage * 100 : null)}% / ${fmt(isNumber(row.speed_coverage) ? row.speed_coverage * 100 : null)}%`]].map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-muted-foreground">{k}{k === '觀測／模擬旅行時間' && <TravelTimeNote reasons={row.comparison_reasons} />}</dt><dd className="text-right tabular-nums">{v}</dd></div>)}</dl><p className="text-xs text-muted-foreground">初速為第一筆有效速度的估計值。</p><SpeedChart key={selected} id={detail.simulation_id} vehicle={row} maxWindow={cap.limits.max_window_s} time={time} onSeek={t => setSeek({ time: t })} /><Issues items={row.comparison_reasons?.filter(r => !['observed_truncated', 'simulated_truncated'].includes(r.code))} /></> : <Notice>{vehicleQuery.trim() ? '找不到此車號' : '點選場景中的車輛，或輸入車號。'}</Notice>}
  </aside></div>
    <div className={panel}><div className="mb-4 flex gap-2">{[['summary', '比較摘要'], ['vehicles', '全部車輛'], ['run', '實驗與下載']].map(([k, label]) => <button key={k} className={`${control} ${tab === k ? 'bg-primary text-primary-foreground' : ''}`} onClick={() => setTab(k)}>{label}</button>)}</div>
      {tab === 'summary' && <div className="space-y-4"><div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">{Object.entries(countLabels).map(([k, label]) => <div key={k} className="rounded-md bg-muted p-3"><p className="text-xs text-muted-foreground">{label}</p><strong className="text-xl tabular-nums">{fmt(comparison.counts[k], 0)}</strong></div>)}</div><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b text-left"><th className="py-2">指標</th><th>有效車輛 n</th><th>排除</th><th>平均</th><th>P50</th><th>P95</th></tr></thead><tbody>{Object.entries(metricLabels).map(([k, label]) => { const m = comparison.metrics[k]; return <tr className="border-b" key={k}><td className="py-2">{label}</td>{['n', 'excluded_count', 'mean', 'p50', 'p95'].map(field => <td key={field}>{fmt(m?.[field])}</td>)}</tr>; })}</tbody></table></div><p className="text-xs text-muted-foreground">— 表示無有效值；完整進出觀測不足時，旅行時間 n 為 0。位置與速度差異不代表辨識準確率。</p><ReasonSummary vehicles={vehicles} /></div>}
      {tab === 'vehicles' && <VehicleTable rows={vehicles} pageSize={cap.limits.default_list_limit} onSelect={jump} selected={selected} />}
      {tab === 'run' && <div className="space-y-3"><p className="break-all text-sm">實驗：{detail.simulation_id}<br />來源檔案：{detail.source.artifact_id}<br />SHA256：{detail.source.checksum_sha256}<br />SUMO：{detail.runtime.sumo_version || '—'} · 實際步長：{fmt(detail.runtime.step_length_s)} 秒<br />比較政策：{comparison.policy.id} / {comparison.policy.version}</p><details><summary className="cursor-pointer text-sm">參數與來源快照</summary><pre className="mt-2 max-h-64 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify({ parameters: detail.parameters, source: detail.source, runtime: detail.runtime, comparison_policy: comparison.policy }, null, 2)}</pre></details><div className="flex flex-wrap gap-2">{artifacts.items?.map(a => { const href = artifactLink(a); return href && <a className={control} key={a.artifact_id || href} href={href} download>{a.filename || a.kind || a.artifact_type || '下載檔案'}</a>; })}</div>{!artifacts.items?.length && <Notice>沒有可下載的結果檔。</Notice>}</div>}
    </div>
  </div>;
}
function TravelTimeNote({ reasons = [] }) {
  const truncated = reasons.filter(r => ['observed_truncated', 'simulated_truncated'].includes(r.code));
  if (!truncated.length) return null;
  return <details className="relative ml-1 inline-block align-middle"><summary aria-label="旅行時間說明" className="cursor-pointer list-none text-xs text-muted-foreground">ⓘ</summary><div className="absolute left-0 top-full z-30 mt-1 w-52 rounded-md border border-border bg-card p-2 text-xs text-foreground shadow-lg">{truncated.map(r => <p key={r.code}>{r.code === 'observed_truncated' ? 'SSAS' : 'SUMO'}：未記錄完整進出觀測區的過程。</p>)}<p>因此無法比較完整旅行時間，以 — 表示。</p></div></details>;
}
function ReasonSummary({ vehicles }) {
  const reasons = new Map();
  vehicles.forEach(v => (v.comparison_reasons || []).forEach(r => { const old = reasons.get(r.code); if (old) old.count++; else reasons.set(r.code, { ...r, count: 1, vehicle_ids: [] }); }));
  return <Issues items={[...reasons.values()]} />;
}
const columns = [['vehicle_id', '車號'], ['entry_delay_s', '進入延遲 s'], ['speed_mae_mps', '速度誤差 m/s'], ['position_rmse_m', '位置誤差 m'], ['observed_travel_time_s', '觀測旅行 s'], ['simulated_travel_time_s', '模擬旅行 s'], ['travel_time_delta_s', '時間差 s']];
function VehicleTable({ rows, pageSize, selected, onSelect }) {
  const [query, setQuery] = useState(''), [field, setField] = useState('vehicle_id'), [descending, setDescending] = useState(false), [page, setPage] = useState(0);
  const sorted = useMemo(() => sortVehicles(rows.filter(r => vehicleLabel(r.vehicle_id).toLowerCase().includes(query.toLowerCase())), field, descending), [rows, query, field, descending]);
  if (!(pageSize > 0)) return <Notice>缺少列表分頁設定</Notice>;
  const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
  return <div className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-2"><input aria-label="篩選車輛清單" placeholder="篩選車號" className={control} value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} /><span className="text-xs text-muted-foreground">已載入全部 {rows.length} 輛 · 點選欄名排序</span></div><div className="max-h-96 overflow-auto"><table className="w-full whitespace-nowrap text-sm"><thead className="sticky top-0 bg-card"><tr>{columns.map(([k, label]) => <th key={k} className="border-b px-2 py-2 text-left" aria-sort={field === k ? descending ? 'descending' : 'ascending' : 'none'}><button onClick={() => { setField(k); setDescending(field === k ? !descending : false); setPage(0); }}>{label} {field === k ? descending ? '↓' : '↑' : ''}</button></th>)}<th>狀態／無法比較原因</th></tr></thead><tbody>{sorted.slice(page * pageSize, (page + 1) * pageSize).map(r => <tr key={r.vehicle_id} className={`border-b ${selected === String(r.vehicle_id) ? 'bg-muted' : ''}`}><td className="px-2 py-2"><button className="text-primary underline" onClick={() => onSelect(r)}>{vehicleLabel(r.vehicle_id)}</button></td>{columns.slice(1).map(([k]) => <td className="px-2" key={k}>{fmt(r[k])}</td>)}<td className="max-w-md whitespace-normal px-2 py-2">{arrivalText(r.arrival_status)}<Issues items={r.comparison_reasons} /></td></tr>)}</tbody></table></div><div className="flex items-center justify-end gap-2"><button className={control} disabled={page === 0} onClick={() => setPage(p => p - 1)}>上一頁</button><span className="text-sm">{page + 1} / {pages} · {sorted.length} 輛</span><button className={control} disabled={page + 1 >= pages} onClick={() => setPage(p => p + 1)}>下一頁</button></div></div>;
}
function SpeedChart({ id, vehicle, maxWindow, time, onSeek }) {
  const [state, setState] = useState({ tracks: null, error: '' });
  const [retry, setRetry] = useState(0);
  const bounds = [vehicle.observed_first_s, vehicle.simulated_first_s, vehicle.observed_last_s, vehicle.simulated_last_s].filter(isNumber);
  const start = Math.min(...bounds), end = Math.max(...bounds);
  useEffect(() => {
    const ac = new AbortController(); setState({ tracks: null, error: '' });
    const load = async () => {
      if (!(maxWindow > 0) || !Number.isFinite(start) || !Number.isFinite(end)) throw new Error('缺少逐車時間範圍');
      const samples = [];
      for (const [from, to] of trajectoryWindows(start, afterTime(end), maxWindow)) samples.push(...await getTrajectoryWindow(id, from, to, ac.signal, vehicle.vehicle_id));
      ac.signal.throwIfAborted(); setState({ tracks: indexTracks(samples), error: '' });
    };
    load().catch(e => { if (!ac.signal.aborted) setState({ tracks: null, error: sumoError(e) }); });
    return () => ac.abort();
  }, [id, vehicle.vehicle_id, start, end, maxWindow, retry]);
  if (state.error) return <Notice>{state.error} <button className={control} onClick={() => setRetry(x => x + 1)}>重試</button></Notice>;
  if (!state.tracks) return <Notice>載入此車完整速度曲線…</Notice>;
  const values = [...state.tracks.values()].flat().map(p => p.speed_mps).filter(isNumber);
  if (!values.length) return <Notice>此車沒有有效速度。</Notice>;
  const maximum = Math.max(...values) * 3.6 || 1;
  const x = t => 28 + (t - start) / (end - start || 1) * 244, y = v => 128 - v * 3.6 / maximum * 100;
  return <div><div className="flex flex-wrap items-center justify-between gap-1 text-xs"><span className="font-medium">速度比較</span><span className="flex gap-2"><span className="inline-flex items-center gap-1"><span aria-hidden="true" className="inline-block w-3 border-t-2" style={{ borderColor: '#0284c7' }} />SSAS 觀測</span><span className="inline-flex items-center gap-1"><span aria-hidden="true" className="inline-block w-3 border-t-2" style={{ borderColor: '#ea580c' }} />SUMO 模擬</span></span></div><svg role="img" aria-label="速度比較：X 軸為物理時間（秒），Y 軸為速度（km/h）；藍線為 SSAS 觀測，橘線為 SUMO 模擬" className="w-full cursor-crosshair" viewBox="0 0 290 180" onClick={e => { const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(e.currentTarget.getScreenCTM().inverse()); onSeek(start + Math.max(0, Math.min(1, (p.x - 28) / 244)) * (end - start)); }}>
    <title>點選曲線移動時間</title><text x="28" y="13" fontSize="10" fill="currentColor">速度（km/h）</text><text x="150" y="173" textAnchor="middle" fontSize="10" fill="currentColor">物理時間（秒）</text><path d="M28 24V128H272" fill="none" stroke="#94a3b8" /><text x="24" y="31" textAnchor="end" fontSize="10" fill="currentColor">{fmt(maximum, 0)}</text><text x="24" y="130" textAnchor="end" fontSize="10" fill="currentColor">0</text>
    {[...state.tracks.entries()].flatMap(([key, points]) => chartSegments(points).map((segment, i) => { let open = false; const d = segment.map(p => { if (!isNumber(p.speed_mps)) { open = false; return ''; } const cmd = open ? 'L' : 'M'; open = true; return `${cmd}${x(p.time_s)} ${y(p.speed_mps)}`; }).join(' '); return <path key={`${key}:${i}`} d={d} fill="none" stroke={key.startsWith('observed:') ? '#0284c7' : '#ea580c'} strokeWidth="2" />; }))}
    {[...state.tracks.entries()].flatMap(([key, points]) => points.filter(p => isNumber(p.speed_mps)).map(p => <circle key={`${key}:${p.time_s}`} cx={x(p.time_s)} cy={y(p.speed_mps)} r="1.5" fill={key.startsWith("observed:") ? "#0284c7" : "#ea580c"} />))}
    {time >= start && time <= end && <path d={`M${x(time)} 24V128`} stroke="#64748b" strokeDasharray="3 3" />}<text x="28" y="150" fontSize="10" fill="currentColor">{fmt(start)} s</text><text x="272" y="150" textAnchor="end" fontSize="10" fill="currentColor">{fmt(end)} s</text>
  </svg></div>;
}

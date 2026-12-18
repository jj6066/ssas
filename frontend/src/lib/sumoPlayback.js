export const isNumber = (v) => typeof v === 'number' && Number.isFinite(v);
export const formatNumber = (v, digits = 2) => isNumber(v) ? v.toLocaleString('zh-TW', { maximumFractionDigits: digits }) : '—';
export const vehicleLabel = (id) => String(id).replace(/^v/i, '').replace(/^0+(?=\d)/, '');
export function sceneLabelKeys(positions, source) {
  const labels = new Map();
  for (const p of positions) {
    if (source !== 'overlay' && p.source !== source) continue;
    if (!labels.has(p.vehicle_id) || p.source === 'observed') labels.set(p.vehicle_id, `${p.source}:${p.vehicle_id}`);
  }
  return new Set(labels.values());
}
export const activeSimulation = (status) => ['queued', 'running', 'cancelling'].includes(status);
export const statusText = (status) => ({ queued: '排隊中', running: '執行中', cancelling: '取消中', succeeded: '已完成', failed: '失敗', cancelled: '已取消' }[status] || status);
export const phaseText = (phase) => ({ queued: '等待執行', validating: '驗證來源', simulating: '模擬車流', processing: '整理比較結果', completed: '完成', failed: '失敗', cancelled: '已取消' }[phase] || phase);
export const arrivalText = (status) => ({ not_departed: '未進入', running_at_end: '結束時仍在行駛', arrived: '已到達', removed: '已移除' }[status] || '—');
export const afterTime = (t) => t + Number.EPSILON * Math.max(1, Math.abs(t));
// Keep each half-open request within the API limit after floating-point subtraction.
// Carry the exact previous endpoint forward so no samples fall into a rounding gap.
export function* trajectoryWindows(start, end, maximum) {
  if (![start, end, maximum].every(isNumber) || maximum <= 0 || end <= start) throw new Error('缺少有效軌跡時間範圍');
  while (start < end) {
    let next = Math.min(end, start + maximum);
    if (next - start > maximum) next -= Number.EPSILON * Math.max(1, Math.abs(next));
    if (!(next > start && next - start <= maximum)) throw new Error('軌跡時間區間無法切分');
    yield [start, next];
    start = next;
  }
}
export function timeline(scene) {
  const t = scene.time_basis;
  const values = [t.observed_begin_s, t.observed_end_s, t.simulated_begin_s, t.simulated_end_s].filter(isNumber);
  if (!values.length) throw new Error('缺少有效物理時間');
  return { start: Math.min(...values), end: Math.max(...values) };
}
export function indexTracks(samples) {
  const tracks = new Map();
  for (const p of samples) {
    const k = `${p.source}:${p.vehicle_id}`;
    if (!tracks.has(k)) tracks.set(k, []);
    tracks.get(k).push(p);
  }
  for (const points of tracks.values()) points.sort((a, b) => a.time_s - b.time_s);
  return tracks;
}
export function positionAt(points, time, smooth, policy) {
  let lo = 0, hi = points.length;
  while (lo < hi) { const mid = (lo + hi) >>> 1; if (points[mid].time_s < time) lo = mid + 1; else hi = mid; }
  const b = points[lo];
  if (b?.time_s === time) return b;
  const a = points[lo - 1];
  if (!a || !b || !a.segment_id || a.segment_id !== b.segment_id) return null;
  const gap = b.time_s - a.time_s;
  const maximum = policy?.[`max_${a.source}_gap_s`];
  if (!isNumber(maximum) || gap <= 0 || gap > maximum) return null;
  if (!smooth) return { ...a, held: true };
  const f = (time - a.time_s) / gap;
  const angleDelta = Math.atan2(Math.sin(b.heading_rad - a.heading_rad), Math.cos(b.heading_rad - a.heading_rad));
  return { ...a, time_s: time, x_m: a.x_m + f * (b.x_m - a.x_m), y_m: a.y_m + f * (b.y_m - a.y_m), heading_rad: a.heading_rad + f * angleDelta, speed_mps: isNumber(a.speed_mps) && isNumber(b.speed_mps) ? a.speed_mps + f * (b.speed_mps - a.speed_mps) : null, interpolated: true };
}
export function sortVehicles(rows, field, descending) {
  return [...rows].sort((a, b) => {
    const x = field === 'vehicle_id' ? Number(a.vehicle_id) : a[field];
    const y = field === 'vehicle_id' ? Number(b.vehicle_id) : b[field];
    if (!isNumber(x)) return isNumber(y) ? 1 : Number(a.vehicle_id) - Number(b.vehicle_id);
    if (!isNumber(y)) return -1;
    return (descending ? y - x : x - y) || Number(a.vehicle_id) - Number(b.vehicle_id);
  });
}
export function chartSegments(points) {
  const result = [];
  for (const p of points) {
    const previous = result.at(-1)?.at(-1);
    if (!previous || previous.segment_id !== p.segment_id) result.push([]);
    result.at(-1).push(p);
  }
  return result;
}

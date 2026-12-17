import { api } from './client.js';

const runPath = (id) => `/api/runs/${encodeURIComponent(id)}`;
const simPath = (id) => `/api/sumo-simulations/${encodeURIComponent(id)}`;
const get = (url, signal) => api.request(url, { signal, cache: 'no-store' });
export const sumoApi = {
  capabilities: (run, signal) => get(`${runPath(run)}/sumo-capabilities`, signal),
  history: (run, cursor, signal) => get(`${runPath(run)}/sumo-simulations${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, signal),
  detail: (id, signal) => get(simPath(id), signal),
  create: (run, body, key, signal) => api.request(`${runPath(run)}/sumo-simulations`, { method: 'POST', signal, headers: { 'Idempotency-Key': key }, body: JSON.stringify(body) }),
  cancel: (id, signal) => api.request(`${simPath(id)}/cancel`, { method: 'POST', signal }),
  result: (id, part, signal) => {
    if (!['scene', 'comparison', 'artifacts'].includes(part)) throw new Error('未知結果種類');
    return get(`${simPath(id)}/${part}`, signal);
  },
};

// Never publish partial pages to the viewer or sort an incomplete vehicle list.
export async function collectPages(url, params, field, signal, onCount = (_count) => {}) {
  const items = [], seen = new Set();
  let cursor = null;
  do {
    signal?.throwIfAborted();
    const query = new URLSearchParams(params);
    if (cursor) query.set('cursor', cursor);
    const page = await get(`${url}?${query}`, signal);
    const expected = url.split("/")[3];
    if (field === "samples" && page.simulation_id !== expected) throw new Error("結果所屬實驗不一致");
    if (field === "samples" && (page.source !== params.source || page.start_s !== Number(params.start_s) || page.end_s !== Number(params.end_s))) throw new Error("軌跡時間窗不一致");
    signal?.throwIfAborted();
    if (!Array.isArray(page?.[field])) throw new Error('回應資料格式不完整');
    if (field === 'samples' && (page.complete !== !page.next_cursor)) throw new Error('軌跡分頁狀態不一致');
    items.push(...page[field]);
    onCount(items.length);
    cursor = page.next_cursor;
    if (cursor && seen.has(cursor)) throw new Error('分頁游標重複，已停止載入');
    if (cursor) seen.add(cursor);
  } while (cursor);
  return items;
}
export const getVehicles = (id, signal, onCount) => collectPages(`${simPath(id)}/vehicles`, {}, 'items', signal, onCount);
export const getTrajectoryWindow = async (id, start, end, signal, vehicleId = null) => {
  const params = { source: 'both', start_s: String(start), end_s: String(end) };
  if (vehicleId !== null) params.vehicle_id = String(vehicleId);
  return collectPages(`${simPath(id)}/trajectories`, params, 'samples', signal);
};
export function sumoError(error) {
  if (error?.status === 404 && !error?.data?.detail?.code) return 'SUMO 服務尚未啟用，或此分析無法存取。';
  return error?.message || '無法取得 SUMO 資料';
}
export function artifactLink(item) {
  return typeof item?.content_url === 'string' && /^\/api\/artifacts\/[a-zA-Z0-9-]+\/content$/.test(item.content_url) ? item.content_url : null;
}

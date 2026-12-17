import React, { useRef, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { sumoApi, sumoError } from '@/api/sumoSimulation';
import { control, Issues } from './Shared';

export default function CreateSimulation({ runId, capabilities: cap, onClose, onCreated }) {
  const sources = cap.source_options || [];
  const [sourceId, setSourceId] = useState(sources.find(s => s.ready)?.source_artifact_id || '');
  const source = sources.find(s => s.source_artifact_id === sourceId);
  const [mode, setMode] = useState(source?.modes?.includes('routes') ? 'routes' : source?.modes?.[0] || '');
  const [values, setValues] = useState(() => Object.fromEntries(Object.entries(cap.parameter_policy || {}).map(([k, v]) => [k, v.default])));
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const request = useRef(null);
  const [uncertain, setUncertain] = useState(false);
  const valid = source?.ready && source?.modes?.includes(mode) && ['seed', 'step_length_s', 'drain_time_s'].every(k => {
    const p = cap.parameter_policy?.[k], v = values[k];
    return p && typeof v === 'number' && Number.isFinite(v) && v >= p.min && v <= p.max && (k !== 'seed' || Number.isInteger(v));
  });
  const submit = async (e) => {
    e.preventDefault(); if (busy || (!uncertain && !valid)) return;
    if (!request.current) request.current = { key: crypto.randomUUID(), body: { source_artifact_id: sourceId, source_token: source.source_token, mode, seed: values.seed, step_length_s: values.step_length_s, drain_time_s: values.drain_time_s } };
    setBusy(true); setError('');
    try { const result = await sumoApi.create(runId, request.current.body, request.current.key); onCreated(result); }
    catch (err) {
      setError(sumoError(err));
      // Network/5xx may have committed. Keep the original signed token and body.
      const unknown = !err.status || err.status >= 500;
      setUncertain(unknown); if (!unknown) request.current = null;
    } finally { setBusy(false); }
  };
  return <Dialog.Root open onOpenChange={open => { if (!open && !busy) onClose(); }}><Dialog.Portal><Dialog.Overlay className="fixed inset-0 z-50 bg-black/60" /><Dialog.Content className="fixed left-1/2 top-1/2 z-50 max-h-[90vh] w-[min(32rem,95vw)] -translate-x-1/2 -translate-y-1/2 space-y-4 overflow-auto rounded-xl border bg-background p-6"><div><Dialog.Title className="text-lg font-semibold">新增 SUMO 模擬</Dialog.Title><Dialog.Description className="text-sm text-muted-foreground">以目前分析的匯出包建立獨立實驗。</Dialog.Description></div>
    <form onSubmit={submit} className="space-y-4"><fieldset disabled={busy || uncertain} className="space-y-3">
      <label className="block text-sm">來源匯出包<select aria-label="來源匯出包" className={`${control} mt-1 w-full`} value={sourceId} onChange={e => { setSourceId(e.target.value); const s = sources.find(x => x.source_artifact_id === e.target.value); setMode(s?.modes?.includes('routes') ? 'routes' : s?.modes?.[0] || ''); }}><option value="">選擇來源</option>{sources.map(s => <option key={s.source_artifact_id} value={s.source_artifact_id}>{s.source_artifact_id} · {s.ready ? '可用' : '未就緒'}</option>)}</select></label>
      <Issues items={source?.blockers} /><Issues items={source?.warnings} />
      <label className="block text-sm">需求模式<select aria-label="需求模式" className={`${control} ml-2`} value={mode} onChange={e => setMode(e.target.value)}>{source?.modes?.map(m => <option key={m} value={m}>{m === 'routes' ? '逐車需求（routes）' : '流量需求（flows）'}</option>)}</select></label>
      <details><summary className="cursor-pointer text-sm">進階參數</summary><div className="mt-3 space-y-3">{[['seed', '隨機種子'], ['step_length_s', '模擬步長（秒）'], ['drain_time_s', '排空時間（秒）']].map(([k, label]) => { const p = cap.parameter_policy?.[k]; return <label key={k} className="block text-sm">{label}<input aria-label={label} type="number" required className={`${control} mt-1 w-full`} value={values[k] ?? ''} min={p?.min} max={p?.max} step={k === 'seed' ? 1 : 'any'} onChange={e => setValues(v => ({ ...v, [k]: e.target.value === '' ? '' : Number(e.target.value) }))} /><span className="text-xs text-muted-foreground">允許範圍 {p?.min}–{p?.max}，預設 {p?.default}</span></label>; })}</div></details>
    </fieldset>
    {error && <p role="alert" className="text-sm text-red-600">{error}</p>}{uncertain && <p className="text-sm">送出結果尚未確認。重試會使用原請求，不另建重複實驗；也可關閉後重新整理歷史清單查核。</p>}
    <div className="flex justify-end gap-2"><button type="button" className={control} disabled={busy} onClick={onClose}>關閉</button><button className={`${control} bg-primary text-primary-foreground`} disabled={busy || (!uncertain && !valid)}>{busy ? '送出中…' : uncertain ? '重試原請求' : '建立模擬'}</button></div></form>
  </Dialog.Content></Dialog.Portal></Dialog.Root>;
}

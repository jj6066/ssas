import React, { useCallback, useEffect, useState } from 'react';
import { sumoApi, getVehicles, sumoError } from '@/api/sumoSimulation';
import { activeSimulation, statusText, phaseText, formatNumber as fmt } from '@/lib/sumoPlayback';
import CreateSimulation from './sumo/CreateSimulation';
import SimulationResults from './sumo/SimulationResults';
import { control, panel, Issues, Notice } from './sumo/Shared';

export default function SumoSimulation({ project }) {
  const run = project.run;
  const [revision, setRevision] = useState(0), [cap, setCap] = useState(null), [history, setHistory] = useState([]), [cursor, setCursor] = useState(null);
  const [selected, setSelected] = useState(''), [error, setError] = useState(''), [loading, setLoading] = useState(true), [create, setCreate] = useState(false), [more, setMore] = useState(false);
  useEffect(() => {
    const ac = new AbortController(); setLoading(true); setError(''); setCap(null);
    if (!run) { setError('此專案尚無分析結果。'); setLoading(false); return () => ac.abort(); }
    Promise.all([sumoApi.capabilities(run, ac.signal), sumoApi.history(run, null, ac.signal)]).then(([c, h]) => {
      if (ac.signal.aborted) return;
      if (c.run_id !== run || h.items.some(x => x.run_id !== run)) throw new Error('來源分析不一致，已停止載入');
      setCap(c); setHistory(h.items); setCursor(h.next_cursor); setSelected(id => id || h.items[0]?.simulation_id || '');
    }).catch(e => { if (!ac.signal.aborted) setError(sumoError(e)); }).finally(() => { if (!ac.signal.aborted) setLoading(false); });
    return () => ac.abort();
  }, [run, revision]);
  const updateHistory = useCallback(d => setHistory(rows => rows.some(r => r.simulation_id === d.simulation_id) ? rows.map(r => r.simulation_id === d.simulation_id ? d : r) : [d, ...rows]), []);
  const loadMore = async () => { setMore(true); try { const h = await sumoApi.history(run, cursor); if (h.items.some(x => x.run_id !== run)) throw new Error('來源分析不一致'); setHistory(rows => [...rows, ...h.items.filter(x => !rows.some(r => r.simulation_id === x.simulation_id))]); setCursor(h.next_cursor); } catch (e) { setError(sumoError(e)); } finally { setMore(false); } };
  return <section aria-label="SUMO 模擬" className="space-y-4">
    <div className={`${panel} flex flex-wrap items-center justify-between gap-3`}><div><h2 className="font-semibold">SUMO 現況模擬</h2><p className="text-xs text-muted-foreground">{project.name || project.title} · 分析 {run}</p></div><div className="flex flex-wrap gap-2"><button className={control} onClick={() => setRevision(x => x + 1)} disabled={loading}>重新整理</button><button className={`${control} bg-primary text-primary-foreground`} disabled={!cap?.available || !cap?.permissions?.can_create || !cap?.source_options?.some(s => s.ready)} onClick={() => setCreate(true)}>新增模擬</button></div></div>
    {loading && <Notice>讀取模擬服務與歷史紀錄…</Notice>}{error && <p role="alert" className={`${panel} text-red-600`}>{error}</p>}
    {cap && <><Issues items={cap.blockers} />{!selected && <Issues items={cap.warnings} />}<details className="text-sm"><summary className="cursor-pointer text-muted-foreground">來源檢查：{cap.source_options?.filter(s => s.ready).length || 0} 個可用匯出包</summary>{cap.source_options?.map(s => <div className="mt-2" key={s.source_artifact_id}><p className="break-all text-xs">{s.source_artifact_id} · {s.ready ? "可用" : "未就緒"}</p><Issues items={s.blockers} /><Issues items={s.warnings} /></div>)}</details>
      <div className="flex flex-wrap gap-2 items-center"><label className="text-sm">實驗紀錄 <select aria-label="實驗紀錄" className={control} value={selected} onChange={e => setSelected(e.target.value)}><option value="">選擇實驗</option>{history.map(h => <option key={h.simulation_id} value={h.simulation_id}>{new Date(h.created_at).toLocaleString('zh-TW')} · {statusText(h.status)} · {h.simulation_id.slice(0, 8)}</option>)}</select></label>{cursor && <button className={control} disabled={more} onClick={loadMore}>{more ? '載入中…' : '較早紀錄'}</button>}</div>
      {!selected && <Notice>尚未選擇實驗。來源檢查完成後可建立模擬。</Notice>}
      {selected && <Experiment key={selected} id={selected} run={run} cap={cap} revision={revision} onDetail={updateHistory} />}
    </>}
    {create && cap && <CreateSimulation runId={run} capabilities={cap} onClose={() => setCreate(false)} onCreated={d => { setCreate(false); setSelected(d.simulation_id); setRevision(x => x + 1); }} />}
  </section>;
}
function Experiment({ id, run, cap, revision, onDetail }) {
  const [detail, setDetail] = useState(null), [error, setError] = useState(''), [refresh, setRefresh] = useState(0), [cancelling, setCancelling] = useState(false);
  const [results, setResults] = useState(null), [count, setCount] = useState(0);
  useEffect(() => {
    const ac = new AbortController(); let timer;
    setError('');
    const poll = async () => { try {
      const d = await sumoApi.detail(id, ac.signal); if (ac.signal.aborted) return;
      if (d.simulation_id !== id || d.run_id !== run) throw new Error('實驗與來源分析不一致');
      setDetail(d); onDetail(d);
      if (activeSimulation(d.status)) { if (!(d.poll_after_ms > 0)) throw new Error('缺少輪詢間隔'); timer = setTimeout(poll, d.poll_after_ms); }
    } catch (e) { if (!ac.signal.aborted) setError(sumoError(e)); } };
    poll(); return () => { ac.abort(); clearTimeout(timer); };
  }, [id, run, revision, refresh, onDetail]);
  const ready = detail?.status === 'succeeded' && detail?.results_ready;
  useEffect(() => {
    if (!ready) return;
    const ac = new AbortController(); setResults(null); setCount(0);
    Promise.all([sumoApi.result(id, 'scene', ac.signal), sumoApi.result(id, 'comparison', ac.signal), sumoApi.result(id, 'artifacts', ac.signal), getVehicles(id, ac.signal, setCount)]).then(([scene, comparison, artifacts, vehicles]) => {
      if (ac.signal.aborted) return;
      if (scene.simulation_id !== id || scene.run_id !== run || comparison.simulation_id !== id) throw new Error('結果所屬實驗不一致');
      setResults({ scene, comparison, artifacts, vehicles });
    }).catch(e => { if (!ac.signal.aborted) setError(sumoError(e)); });
    return () => ac.abort();
  }, [id, run, ready, refresh, revision]);
  const cancel = async () => { setCancelling(true); try { await sumoApi.cancel(id); setRefresh(x => x + 1); } catch (e) { setError(sumoError(e)); } finally { setCancelling(false); } };
  return <div className="space-y-3">{error && <div role="alert" className={`${panel} text-red-600`}>{error} <button className={control} onClick={() => setRefresh(x => x + 1)}>重試讀取</button></div>}
    {!detail ? <Notice>讀取實驗…</Notice> : <><div className={`${panel} space-y-2`}><div className="flex justify-between gap-2"><strong>{statusText(detail.status)} · {phaseText(detail.phase)}</strong>{activeSimulation(detail.status) && cap.permissions.can_cancel && <button className={control} disabled={cancelling || detail.status === 'cancelling'} onClick={cancel}>取消實驗</button>}</div>
      {activeSimulation(detail.status) && <p className="text-sm">模擬時間 {fmt(detail.progress?.simulation_time_s)} / {fmt(detail.progress?.simulation_end_s)} 秒 · 已載入 {fmt(detail.progress?.loaded, 0)} · 已出發 {fmt(detail.progress?.departed, 0)} · 行駛中 {fmt(detail.progress?.running, 0)} · 等待 {fmt(detail.progress?.waiting, 0)} · 已到達 {fmt(detail.progress?.arrived, 0)}</p>}
      {!results && <Issues items={detail.warnings} />}{detail.error && <p role="alert" className="text-sm text-red-600">{detail.error.message}（{detail.error.code}）</p>}</div>
      {ready && !results && !error && <Notice>載入場景及完整逐車比較…已讀取 {count} 輛</Notice>}
      {ready && results && <SimulationResults key={id} detail={detail} cap={cap} {...results} />}
    </>}
  </div>;
}

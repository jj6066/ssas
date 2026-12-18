import React, { useCallback, useEffect, useState } from 'react';
import { sumoApi, getVehicles, sumoError } from '@/api/sumoSimulation';
import { activeSimulation, statusText, phaseText, formatNumber as fmt } from '@/lib/sumoPlayback';
import ToolkitDownload from './sumo/ToolkitDownload';
import SimulationResults from './sumo/SimulationResults';
import { control, panel, Issues, Notice } from './sumo/Shared';

export default function SumoSimulation({ project }) {
  const [expanded, setExpanded] = useState(false);
  return <section aria-label="SUMO 實驗" className="space-y-3">
    <div className="rounded-xl border border-border bg-card p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <ToolkitDownload />
      </div>
      <p className="text-sm text-muted-foreground">解壓工具包 → 啟動選單 → 選擇模型 ZIP → 執行實驗</p>
      <details className="text-xs text-muted-foreground"><summary className="cursor-pointer w-fit">使用說明</summary><p className="mt-2">需安裝 Python 3.11 以上與 SUMO。Windows 執行 menu.bat，Linux 執行 sh menu.sh。模型 ZIP 保留壓縮狀態；工具包不含模型，同版本只需下載一次。完整操作見包內 README.md。</p></details>
    </div>
    <details className="rounded-xl border border-border bg-card p-3" onToggle={e => setExpanded(e.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-medium">既有模擬紀錄</summary>
      {expanded && <div className="mt-3"><SimulationHistory key={project.run || 'no-run'} project={project} /></div>}
    </details>
  </section>;
}
function SimulationHistory({ project }) {
  const run = project.run;
  const [revision, setRevision] = useState(0), [cap, setCap] = useState(null), [history, setHistory] = useState([]), [cursor, setCursor] = useState(null);
  const [selected, setSelected] = useState(''), [error, setError] = useState(''), [loading, setLoading] = useState(true), [more, setMore] = useState(false);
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
  const current = history.find(h => h.simulation_id === selected);
  const multiple = history.length > 1 || Boolean(cursor);
  const warnings = current?.warnings || cap?.warnings || [];
  const estimatedNetwork = warnings.some(w => w.code === 'estimated_network');
  return <section aria-label="模擬紀錄" className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-3 py-2">
      <div className="flex flex-wrap items-center gap-3">
        {multiple ? <label className="flex items-center gap-2 text-sm">實驗紀錄 <select aria-label="實驗紀錄" className={control} value={selected} onChange={e => setSelected(e.target.value)}>{!selected && <option value="">選擇實驗</option>}{history.map(h => <option key={h.simulation_id} value={h.simulation_id}>{new Date(h.created_at).toLocaleString('zh-TW', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })} · {statusText(h.status)}</option>)}</select></label> : <span role="status" className="text-sm font-medium">{loading ? '載入中…' : current ? statusText(current.status) : '尚無實驗'}</span>}
        {cursor && <button className={control} disabled={more} onClick={loadMore}>{more ? '載入中…' : '較早紀錄'}</button>}
        {estimatedNetwork && <span className="text-xs text-amber-700">路網：影像推估</span>}
      </div>
      <div className="flex gap-2"><button className={control} onClick={() => setRevision(x => x + 1)} disabled={loading}>重新整理</button></div>
    </div>
    {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    {cap && <><Issues items={cap.blockers} />{!selected && <Issues items={cap.warnings?.filter(w => w.code !== 'estimated_network')} />}
      {selected && <Experiment key={selected} id={selected} run={run} cap={cap} revision={revision} onDetail={updateHistory} />}
    </>}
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
    {!detail ? <Notice>讀取實驗…</Notice> : <>{activeSimulation(detail.status) && <div className="space-y-2"><div className="flex items-center justify-between gap-2"><span className="text-sm">{phaseText(detail.phase)}</span>{activeSimulation(detail.status) && cap.permissions.can_cancel && <button className={control} disabled={cancelling || detail.status === 'cancelling'} onClick={cancel}>取消實驗</button>}</div>
      {activeSimulation(detail.status) && <p className="text-sm">模擬時間 {fmt(detail.progress?.simulation_time_s)} / {fmt(detail.progress?.simulation_end_s)} 秒 · 已載入 {fmt(detail.progress?.loaded, 0)} · 已出發 {fmt(detail.progress?.departed, 0)} · 行駛中 {fmt(detail.progress?.running, 0)} · 等待 {fmt(detail.progress?.waiting, 0)} · 已到達 {fmt(detail.progress?.arrived, 0)}</p>}
      </div>}
      {!results && <Issues items={detail.warnings?.filter(w => w.code !== 'estimated_network')} />}{detail.error && <p role="alert" className="text-sm text-red-600">{detail.error.message}</p>}
      {ready && !results && !error && <Notice>載入場景及完整逐車比較…已讀取 {count} 輛</Notice>}
      {ready && results && <SimulationResults key={id} detail={detail} cap={cap} {...results} />}
    </>}
  </div>;
}

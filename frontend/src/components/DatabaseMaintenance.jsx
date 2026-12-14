import React, { useEffect, useRef, useState } from "react";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { databaseMaintenance, isMaintenanceActive } from "@/api/databaseMaintenance";

const operations = { check: "檢查資料表與索引", reindex: "重建索引", vacuum_full: "完整重整資料表" };
const statuses = { idle: "尚無任務", queued: "排隊中", running: "執行中", succeeded: "已完成", failed: "失敗" };
const buttonClass = "rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const bytes = (value) => typeof value === "number" ? `${(value / 1024 / 1024).toLocaleString("zh-TW", { maximumFractionDigits: 2 })} MB` : "—";
const date = (value) => value ? new Date(value).toLocaleString("zh-TW") : "—";

export default function DatabaseMaintenance() {
  const [job, setJob] = useState(null);
  const [operation, setOperation] = useState("check");
  const [confirm, setConfirm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const mounted = useRef(false);
  const targetJob = useRef(undefined);
  const submittingRef = useRef(false);
  const active = isMaintenanceActive(job);
  const canSubmit = Boolean(job) && !active && !loading && !submitting && !error;

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    let cancelled = false;
    let timer;
    const controller = new AbortController();
    async function read(jobId) {
      try {
        const next = await databaseMaintenance.get(jobId, controller.signal);
        if (cancelled) return;
        setJob(next);
        setError("");
        setLoading(false);
        if (isMaintenanceActive(next)) timer = setTimeout(() => read(next.job_id), 3000);
      } catch (err) {
        if (cancelled) return;
        setLoading(false);
        setError(err.status === 404 && !jobId ? "資料庫重整服務尚未提供，請於後臺部署後重新讀取。" : err.message || "無法讀取進度，請重新讀取。");
      }
    }
    setLoading(true);
    read(targetJob.current);
    return () => { cancelled = true; controller.abort(); clearTimeout(timer); };
  }, [refresh]);

  async function submit() {
    if (!canSubmit || submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setConfirm(false);
    try {
      const next = await databaseMaintenance.create(operation);
      if (!mounted.current) return;
      setJob(next);
      targetJob.current = next.job_id;
      setRefresh((value) => value + 1);
    } catch (err) {
      if (mounted.current) setError(err.message || "無法確認任務是否受理，請先重新讀取狀態。");
    } finally {
      submittingRef.current = false;
      if (mounted.current) setSubmitting(false);
    }
  }

  return <section className="rounded-xl border border-border bg-card shadow-soft">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4"><h2 className="font-semibold">資料庫重整</h2><button type="button" className={buttonClass} disabled={loading || submitting} onClick={() => { targetJob.current = undefined; setRefresh((value) => value + 1); }}>重新讀取</button></header>
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-0 flex-1 text-sm font-medium">重整操作<select className="mt-2 block w-full rounded-lg border border-input bg-background px-3 py-2" value={operation} disabled={active || loading || submitting} onChange={(event) => setOperation(event.target.value)}>{Object.entries(operations).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <AlertDialog.Root open={confirm} onOpenChange={setConfirm}>
          <AlertDialog.Trigger asChild><button type="button" className={`${buttonClass} bg-primary text-primary-foreground`} disabled={!canSubmit}>{submitting ? "送出中…" : "開始執行"}</button></AlertDialog.Trigger>
          <AlertDialog.Portal><AlertDialog.Overlay className="fixed inset-0 z-50 bg-black/50" /><AlertDialog.Content className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-border bg-card p-5 shadow-xl">
            <AlertDialog.Title className="text-lg font-semibold">確認{operations[operation]}</AlertDialog.Title>
            <AlertDialog.Description className="mt-3 text-sm text-muted-foreground">{operation === "vacuum_full" ? "完整重整會暫時阻擋資料表讀寫，並需要額外磁碟空間，請在維護時段執行。" : `確定要${operations[operation]}？`}離開頁面後任務仍會繼續。</AlertDialog.Description>
            <div className="mt-5 flex justify-end gap-2"><AlertDialog.Cancel asChild><button className={buttonClass}>取消</button></AlertDialog.Cancel><button type="button" className={`${buttonClass} bg-primary text-primary-foreground`} disabled={!canSubmit} onClick={submit}>確認執行</button></div>
          </AlertDialog.Content></AlertDialog.Portal>
        </AlertDialog.Root>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div aria-live="polite" className="rounded-lg bg-muted/50 p-3 text-sm">
        <div className="flex flex-wrap justify-between gap-2"><strong>{loading ? "讀取中…" : statuses[job?.status] || "無法取得狀態"}</strong>{job?.operation && <span>{operations[job.operation]}</span>}</div>
        {job && job.status !== "idle" && <>
          <p className="mt-2">已完成 {job.completed_tables ?? 0} / {job.total_tables ?? "—"} 張表</p>
          <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground"><span>提交：{date(job.requested_at)}</span><span>開始：{date(job.started_at)}</span><span>結束：{date(job.finished_at)}</span></div>
          {job.status === "failed" && <p role="alert" className="mt-2 text-destructive">{job.error || "重整失敗"}</p>}
          {job.current_table && <p className="mt-2 break-all">資料表：{job.current_table}</p>}
          {job.current_index && <p className="break-all">索引：{job.current_index}</p>}
          {job.error_code && <p className="break-all">錯誤碼：{job.error_code}</p>}
        </>}
      </div>
      {job?.results?.length > 0 && <div className="max-h-[40vh] overflow-auto rounded-lg border border-border"><table className="w-full text-left text-sm"><thead className="sticky top-0 bg-muted"><tr>{["資料表", "重整前", "重整後", "結果"].map((label) => <th key={label} className="whitespace-nowrap p-3">{label}</th>)}</tr></thead><tbody>{job.results.map((result) => <tr key={result.table} className="border-t border-border"><td className="p-3 break-all">{result.table}</td><td className="whitespace-nowrap p-3">{bytes(result.before_bytes)}</td><td className="whitespace-nowrap p-3">{bytes(result.after_bytes)}</td><td className="p-3">{result.vacuum_full ? "完整重整完成" : result.reindexed?.length ? `已重建 ${result.reindexed.length} 個索引` : "檢查完成"}{result.indexes?.length > 0 && <details className="mt-1"><summary className="cursor-pointer text-muted-foreground">索引明細 ({result.indexes.length})</summary>{result.indexes.map((index) => <p key={index.name} className="mt-2 break-all text-xs">{index.name} · {bytes(index.bytes)} · {index.valid && index.ready ? "有效" : "未就緒或無效"}{result.reindexed?.includes(index.name) ? " · 已重建" : ""}</p>)}</details>}</td></tr>)}</tbody></table></div>}
    </div>
  </section>;
}

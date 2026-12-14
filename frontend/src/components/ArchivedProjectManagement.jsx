import React, { useEffect, useRef, useState } from "react";
import { Archive, RefreshCw, Trash2 } from "lucide-react";
import { ARCHIVED_PROJECTS_API_ENABLED, deleteArchivedProject, listArchivedProjects } from "@/api/archivedProjects";

const button = "inline-flex items-center justify-center gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40";
const size = (bytes) => {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)) - 1, units.length - 1);
  return `${(bytes / 1024 ** (index + 1)).toFixed(1)} ${units[index]}`;
};
const date = (value) => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString("zh-TW", { hour12: false }) : "—";

export default function ArchivedProjectManagement({ isSystemAdmin }) {
  const enabled = isSystemAdmin && ARCHIVED_PROJECTS_API_ENABLED;
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [denied, setDenied] = useState(false);
  const [selected, setSelected] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const lock = useRef(false);

  useEffect(() => {
    if (!enabled || denied) return;
    const controller = new AbortController();
    setLoading(true);
    setData({ items: [], total: 0 });
    setError("");
    listArchivedProjects({ page, pageSize, signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (!Array.isArray(result?.items) || !Number.isInteger(result.total) || result.total < 0) throw new Error("封存清單格式錯誤");
      const lastPage = Math.max(1, Math.ceil(result.total / pageSize));
      if (page > lastPage) setPage(lastPage);
      else setData(result);
    }).catch((err) => {
      if (controller.signal.aborted) return;
      setError(err.message || "無法讀取封存資料");
      if ([401, 403].includes(err.status)) setDenied(true);
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [enabled, denied, page, pageSize, revision]);

  const remove = async () => {
    if (!enabled || denied || lock.current || !selected?.can_delete) return;
    lock.current = true;
    setDeleting(true);
    setError("");
    setNotice("");
    try {
      const result = await deleteArchivedProject(selected.project_id);
      if (result?.status !== "deleted" || result.project_id !== selected.project_id) throw new Error("無法確認刪除結果，請重新讀取清單");
      setNotice(`已永久刪除「${selected.project_name}」`);
      setSelected(null);
      setRevision((value) => value + 1);
    } catch (err) {
      setError(err.message || "刪除失敗");
      if ([401, 403].includes(err.status)) setDenied(true);
    } finally {
      lock.current = false;
      setDeleting(false);
    }
  };

  const disabled = !enabled || denied || loading || deleting;
  const pages = Math.max(1, Math.ceil(data.total / pageSize));
  if (!isSystemAdmin) return <p>僅限系統管理員操作。</p>;
  return <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4">
      <h2 className="flex items-center gap-2 font-semibold"><Archive className="h-4 w-4" />封存資料管理</h2>
      <div className="flex items-center gap-3"><span className="text-xs text-muted-foreground">{enabled ? `共 ${data.total} 個專案` : "等待後臺完成"}</span><button type="button" className={button} disabled={disabled} onClick={() => setRevision((value) => value + 1)}><RefreshCw className="h-4 w-4" />重新讀取</button></div>
    </header>
    {error && !selected && <p role="alert" className="px-4 py-2 text-sm text-destructive">{error}</p>}
    {notice && <p role="status" className="px-4 py-2 text-sm">{notice}</p>}
    <div className="max-h-[55vh] overflow-auto">
      <table className="w-full text-left text-sm">
        <thead className="sticky top-0 bg-muted"><tr>{["專案名稱", "調查地點", "封存時間", "可釋放空間", "操作"].map((label) => <th key={label} scope="col" className="whitespace-nowrap px-4 py-3 font-medium">{label}</th>)}</tr></thead>
        <tbody>
          {!data.items.length && <tr><td colSpan={5} className="px-4 py-12 text-center text-muted-foreground">{!enabled ? "功能準備中，尚未讀取封存資料" : loading ? "讀取中…" : error ? "無法載入清單" : "沒有封存專案"}</td></tr>}
          {data.items.map((item) => <tr key={item.project_id} className="border-t border-border">
            <td className="max-w-64 break-words px-4 py-3">{item.project_name}</td><td className="px-4 py-3">{item.site_name}</td><td className="whitespace-nowrap px-4 py-3 text-xs">{date(item.archived_at)}</td><td className="whitespace-nowrap px-4 py-3">{size(item.size_bytes)}</td>
            <td className="px-4 py-3"><button type="button" className={`${button} whitespace-nowrap text-destructive`} disabled={disabled || item.can_delete !== true} onClick={() => { setSelected(item); setError(""); }}><Trash2 className="h-3.5 w-3.5" />永久刪除</button>{item.can_delete !== true && <p className="mt-1 text-xs text-muted-foreground">{item.blocked_reason || "目前不能刪除"}</p>}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
    <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-border p-3 text-sm">
      <label>每頁 <select aria-label="封存資料每頁筆數" value={pageSize} disabled={disabled} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(1); }} className="rounded border border-border bg-background p-1">{[20, 50, 100].map((value) => <option key={value} value={value}>{value}</option>)}</select> 筆</label>
      <div className="flex items-center gap-3"><button type="button" className={button} disabled={disabled || page <= 1} onClick={() => setPage((value) => value - 1)}>上一頁</button><span>{enabled ? `${page} / ${pages}` : "— / —"}</span><button type="button" className={button} disabled={disabled || page >= pages} onClick={() => setPage((value) => value + 1)}>下一頁</button></div>
    </footer>
    {selected && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"><section role="dialog" aria-modal="true" aria-labelledby="archive-delete-title" className="w-full max-w-md rounded-xl border border-border bg-card p-5 shadow-xl">
      <h3 id="archive-delete-title" className="font-semibold">永久刪除專案？</h3><p className="mt-3 break-words text-sm">{selected.site_name} ／ {selected.project_name}</p><p className="mt-2 text-sm text-muted-foreground">刪除專案資料與所屬檔案，無法還原。可釋放空間：{size(selected.size_bytes)}。</p>
      {error && <p role="alert" className="mt-3 text-sm text-destructive">{error}</p>}
      <div className="mt-5 flex justify-end gap-2"><button type="button" autoFocus className={button} disabled={deleting} onClick={() => { setSelected(null); setError(""); }}>取消</button><button type="button" className={`${button} border-destructive bg-destructive text-white`} disabled={disabled} onClick={remove}>{deleting ? "刪除中…" : "確認永久刪除"}</button></div>
    </section></div>}
  </section>;
}

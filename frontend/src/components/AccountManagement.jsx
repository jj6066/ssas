import React, { useEffect, useState } from "react";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { Search, RefreshCw, ShieldCheck, UserRoundX } from "lucide-react";
import { api } from "@/api/client";

const statusLabels = { active: "使用中", pending: "待驗證", suspended: "暫停使用", disabled: "已停用" };
const roleLabels = { owner: "擁有者", admin: "管理員", analyst: "分析員", reviewer: "審查員", viewer: "檢視者" };
const buttonClass = "inline-flex items-center justify-center gap-2 rounded-lg border border-border px-3 py-2 text-sm font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const fieldClass = "rounded-lg border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const date = (value) => value && Number.isFinite(new Date(value).getTime()) ? new Intl.DateTimeFormat("zh-TW", { dateStyle: "short", timeStyle: "short" }).format(new Date(value)) : "—";

export default function AccountManagement({ currentUserId }) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState({ page: 1, pageSize: 20, search: "", status: "" });
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ items: [], total: 0, loading: true, error: "" });
  const [target, setTarget] = useState(null);
  const [saving, setSaving] = useState(false);
  const [disableError, setDisableError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setState({ items: [], total: 0, loading: true, error: "" });
    const params = new URLSearchParams({ page: String(query.page), page_size: String(query.pageSize), search: query.search });
    if (query.status) params.set("status", query.status);
    api.request(`/api/admin/users?${params}`, { signal: controller.signal }).then((data) => {
      if (controller.signal.aborted) return;
      const lastPage = Math.max(1, Math.ceil(data.total / query.pageSize));
      if (query.page > lastPage) {
        setQuery((value) => ({ ...value, page: lastPage }));
        return;
      }
      setState({ items: data.items, total: data.total, loading: false, error: "" });
    }).catch((error) => {
      if (!controller.signal.aborted) setState({ items: [], total: 0, loading: false, error: error.message || "無法讀取帳號清單" });
    });
    return () => controller.abort();
  }, [query, revision]);

  const disable = async () => {
    if (!target || saving) return;
    setSaving(true);
    setDisableError("");
    try {
      await api.request(`/api/admin/users/${encodeURIComponent(target.id)}/disable`, { method: "POST" });
      setNotice(`${target.email} 已停用。`);
      setTarget(null);
      setRevision((value) => value + 1);
    } catch (error) {
      setDisableError(error.message || "停用失敗，請稍後再試");
    } finally {
      setSaving(false);
    }
  };
  const pageCount = Math.max(1, Math.ceil(state.total / query.pageSize));

  return <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft" aria-label="帳號管理">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4">
      <div><h2 className="font-semibold">帳號管理</h2><p className="mt-1 text-xs text-muted-foreground">查看帳號與工作區角色；停用會撤銷登入，保留所有資料。</p></div>
      <button type="button" className={buttonClass} disabled={state.loading || saving} onClick={() => setRevision((value) => value + 1)}><RefreshCw className="h-4 w-4" />重新整理</button>
    </header>
    <form onSubmit={(event) => { event.preventDefault(); setQuery((value) => ({ ...value, page: 1, search: search.trim() })); }} className="flex flex-wrap items-end gap-3 border-b border-border p-4">
      <label className="min-w-0 flex-1 text-xs font-medium">姓名或 Email<input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜尋帳號" className={`${fieldClass} mt-1 block w-full`} /></label>
      <label className="text-xs font-medium">狀態<select value={query.status} onChange={(event) => setQuery((value) => ({ ...value, page: 1, status: event.target.value }))} className={`${fieldClass} mt-1 block`}><option value="">全部狀態</option>{Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <button type="submit" className={buttonClass}><Search className="h-4 w-4" />搜尋</button>
    </form>
    {notice && <p role="status" className="px-4 pt-3 text-sm text-emerald-700 dark:text-emerald-300">{notice}</p>}
    {state.loading ? <p role="status" className="p-10 text-center text-sm text-muted-foreground">正在讀取帳號…</p> : state.error ? <div role="alert" className="p-8 text-center"><p className="mb-3 text-sm text-destructive">{state.error}</p><button type="button" className={buttonClass} onClick={() => setRevision((value) => value + 1)}>重新讀取</button></div> : <>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-muted/40 text-xs text-muted-foreground"><tr>{["帳號", "系統角色", "狀態", "所屬工作區／角色", "註冊／最後登入", "操作"].map((label) => <th key={label} scope="col" className="whitespace-nowrap px-4 py-3 font-medium">{label}</th>)}</tr></thead>
          <tbody className="divide-y divide-border">{state.items.map((account) => <tr key={account.id}>
            <td className="px-4 py-3"><p className="font-medium">{account.full_name || "未設定姓名"}</p><p className="mt-1 text-xs text-muted-foreground">{account.email}</p></td>
            <td className="whitespace-nowrap px-4 py-3 text-xs">{account.is_system_admin ? <span className="inline-flex items-center gap-1 text-primary"><ShieldCheck className="h-4 w-4" />系統管理員</span> : "一般使用者"}</td>
            <td className="whitespace-nowrap px-4 py-3"><span className={`rounded-full px-2 py-1 text-xs ${account.status === "disabled" ? "bg-destructive/10 text-destructive" : "bg-muted text-muted-foreground"}`}>{statusLabels[account.status] || account.status}</span></td>
            <td className="px-4 py-3 text-xs">{account.workspaces.length ? <ul className="space-y-1">{account.workspaces.map((workspace) => <li key={workspace.id}>{workspace.name}<span className="ml-2 text-muted-foreground">{roleLabels[workspace.role] || workspace.role}</span></li>)}</ul> : <span className="text-muted-foreground">無工作區</span>}</td>
            <td className="whitespace-nowrap px-4 py-3 text-xs"><p>{date(account.created_at)}</p><p className="mt-1 text-muted-foreground">{account.last_login_at ? date(account.last_login_at) : "尚未登入"}</p></td>
            <td className="px-4 py-3"><button type="button" className={`${buttonClass} whitespace-nowrap text-destructive`} disabled={saving || account.status === "disabled" || account.is_system_admin || account.id === currentUserId} aria-label={`停用 ${account.email}`} title={account.is_system_admin || account.id === currentUserId ? "不可停用系統管理員或自己" : account.status === "disabled" ? "帳號已停用" : "停用帳號"} onClick={() => { setTarget(account); setDisableError(""); setNotice(""); }}><UserRoundX className="h-4 w-4" />停用</button></td>
          </tr>)}</tbody>
        </table>
        {!state.items.length && <p className="p-10 text-center text-sm text-muted-foreground">沒有符合條件的帳號</p>}
      </div>
      <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-border p-4 text-xs text-muted-foreground">
        <span>共 {state.total} 筆 · 第 {query.page} / {pageCount} 頁</span>
        <div className="flex items-center gap-2"><label>每頁 <select aria-label="每頁筆數" className={fieldClass} value={query.pageSize} onChange={(event) => setQuery((value) => ({ ...value, page: 1, pageSize: Number(event.target.value) }))}>{[20, 50, 100].map((size) => <option key={size} value={size}>{size}</option>)}</select> 筆</label><button type="button" className={buttonClass} disabled={query.page <= 1} onClick={() => setQuery((value) => ({ ...value, page: value.page - 1 }))}>上一頁</button><button type="button" className={buttonClass} disabled={query.page >= pageCount} onClick={() => setQuery((value) => ({ ...value, page: value.page + 1 }))}>下一頁</button></div>
      </footer>
    </>}
    <AlertDialog.Root open={Boolean(target)} onOpenChange={(open) => { if (!open && !saving) setTarget(null); }}>
      <AlertDialog.Portal><AlertDialog.Overlay className="fixed inset-0 z-50 bg-foreground/40 backdrop-blur-sm" /><AlertDialog.Content className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-border bg-card p-6 shadow-float" onEscapeKeyDown={(event) => { if (saving) event.preventDefault(); }}>
        <AlertDialog.Title className="text-lg font-semibold">停用此帳號？</AlertDialog.Title>
        <AlertDialog.Description className="mt-3 break-words text-sm leading-6 text-muted-foreground">{target?.full_name || target?.email}（{target?.email}）將無法登入，現有登入也會失效。工作區、成員關係、影片與分析資料都會保留。目前不提供恢復帳號功能。</AlertDialog.Description>
        {disableError && <p role="alert" className="mt-3 text-sm text-destructive">{disableError}</p>}
        <div className="mt-6 flex justify-end gap-2"><AlertDialog.Cancel className={buttonClass} disabled={saving}>取消</AlertDialog.Cancel><button type="button" className={`${buttonClass} bg-destructive text-destructive-foreground hover:bg-destructive/90`} disabled={saving} onClick={disable}>{saving ? "停用中…" : "確認停用"}</button></div>
      </AlertDialog.Content></AlertDialog.Portal>
    </AlertDialog.Root>
  </section>;
}

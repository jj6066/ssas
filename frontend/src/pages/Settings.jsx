import React, { useState } from "react";
import AccountManagement from "@/components/AccountManagement";
import DatabaseMaintenance from "@/components/DatabaseMaintenance";
import ArchivedProjectManagement from "@/components/ArchivedProjectManagement";
import useSystemResources from "@/hooks/useSystemResources";
import { useAuth } from "@/lib/AuthContext";
import { Archive, Cpu, Database, Gauge, History, Settings as SettingsIcon, Users } from "lucide-react";

const sections = [
  { id: "resources", label: "工作與資源", icon: Gauge },
  { id: "accounts", label: "帳號管理", icon: Users },
  { id: "archives", label: "封存資料管理", icon: Archive },
  { id: "database", label: "資料庫重整", icon: Database },
  { id: "history", label: "操作紀錄", icon: History },
];
const inputClass = "mt-2 w-full rounded-lg border border-input bg-background px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const buttonClass = "inline-flex items-center justify-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50";

function Pending() {
  return <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-muted px-2.5 py-1 text-xs text-muted-foreground"><span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/50" />尚未接入</span>;
}
function Panel({ title, description, children }) {
  return <section className="rounded-xl border border-border bg-card shadow-soft"><header className="border-b border-border p-5"><h2 className="font-semibold">{title}</h2>{description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}</header><div className="p-5">{children}</div></section>;
}
function Empty({ icon: Icon, title, description }) {
  return <div className="flex flex-col items-center px-4 py-10 text-center"><div className="rounded-full bg-muted p-3"><Icon className="h-6 w-6 text-muted-foreground" /></div><p className="mt-4 font-medium">{title}</p><p className="mt-2 max-w-lg text-sm leading-relaxed text-muted-foreground">{description}</p></div>;
}

export default function Settings() {
  const { user } = useAuth();
  return <SettingsView user={user} />;
}

export function SettingsView({ user }) {
  const isSystemAdmin = user?.is_system_admin === true;
  const [section, setSection] = useState("resources");
  const { resources, draft, loading, saving, error, readError, notice, denied, changed, edit, reset, save, refresh } = useSystemResources(isSystemAdmin && section === "resources");
  const concurrencyLimit = draft.concurrency_limit;
  const invalidLimit = !Number.isSafeInteger(Number(concurrencyLimit)) || Number(concurrencyLimit) < 1 || Number(concurrencyLimit) > 2147483647;
  const canEdit = isSystemAdmin && !denied && Boolean(resources) && !saving;
  const recommended = !readError && Number.isSafeInteger(resources?.recommended_concurrency) && resources.recommended_concurrency > 0 ? resources.recommended_concurrency : null;
  const percent = (value) => typeof value === "number" && Number.isFinite(value) ? `${value.toFixed(1)}%` : "—";

  return <div className="mx-auto max-w-7xl space-y-4 pb-2">
    <header className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex items-center gap-3"><div className="rounded-xl bg-primary/10 p-3 text-primary"><SettingsIcon className="h-6 w-6" /></div><div><h1 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">系統設定</h1></div></div>
      <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-700 dark:text-amber-300">{section !== "history" ? (isSystemAdmin && !denied ? "系統管理員" : "僅限系統管理員") : "尚未接入"}</span>
    </header>
    <div className="grid items-start gap-6 lg:grid-cols-[200px_minmax(0,1fr)]">
      <nav aria-label="設定分類" className="flex flex-wrap gap-1 rounded-xl border border-border bg-card p-2 lg:sticky lg:top-4 lg:flex-col">
        {sections.map(({ id, label, icon: Icon }) => <button key={id} type="button" disabled={!isSystemAdmin || denied} aria-current={section === id ? "page" : undefined} onClick={() => setSection(id)} className={`flex items-center gap-2.5 rounded-lg px-3 py-3 text-left text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${section === id ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}><Icon className="h-4 w-4" />{label}</button>)}
      </nav>
      <div className="min-w-0 space-y-4">
        {!isSystemAdmin && <p className="rounded-xl border border-border bg-card p-5 text-sm text-muted-foreground">系統設定僅限系統管理員操作。</p>}
        {isSystemAdmin && section === "resources" && <>
          {readError && <div role="alert" className="flex items-center justify-between gap-3 text-sm text-destructive"><span>{readError}；畫面數值可能不是最新資料。</span><button type="button" onClick={refresh} className={buttonClass}>重新讀取</button></div>}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[["CPU 使用量", "cpu_usage_percent"], ["RAM 使用量", "memory_usage_percent"], ["GPU 使用量", "gpu_usage_percent"], ["顯示記憶體", "gpu_memory_usage_percent"]].map(([label, key]) => <section key={label} className="rounded-xl border border-border bg-card p-4"><div className="flex items-center justify-between gap-2"><p className="text-sm text-muted-foreground">{label}</p><Cpu className="h-4 w-4 text-muted-foreground" /></div><p className="my-2 text-2xl font-semibold text-muted-foreground">{loading ? "…" : percent(resources?.[key])}</p></section>)}</div>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
            <Panel title="並行執行上限" description="">
              <div className="mb-5 flex flex-wrap gap-4 rounded-lg bg-muted/50 p-3 text-sm"><span>執行中 <strong>{resources?.running_jobs ?? "—"}</strong></span><span>排隊中 <strong>{resources?.queued_jobs ?? "—"}</strong></span><span>目前生效上限 <strong>{resources?.concurrency_limit ?? "—"}</strong></span></div>
              <label className="block text-sm font-medium">並行執行上限<input type="number" min="1" max="2147483647" step="1" disabled={!canEdit} inputMode="numeric" value={concurrencyLimit} placeholder="輸入預計上限" onChange={(event) => edit({ concurrency_limit: event.target.value })} className={inputClass} aria-invalid={invalidLimit} aria-describedby="limits-feedback" /></label>
              {concurrencyLimit !== "" && invalidLimit && <p id="limits-feedback" role="alert" className="mt-2 text-xs text-destructive">請輸入 1 至 2147483647 的整數。</p>}

            </Panel>
            <Panel title="建議工作數" description=""><div className="flex h-full flex-col items-center justify-center py-4 text-center"><Gauge className="h-7 w-7 text-primary" /><p className="mt-3 text-sm text-muted-foreground">{recommended ?? (readError ? "暫無可用建議" : "尚無足夠資料估算")}</p><button type="button" onClick={() => edit({ concurrency_limit: String(recommended) })} disabled={!canEdit || recommended === null} className={`${buttonClass} mt-4`}>套用建議</button></div></Panel>
          </div>
        </>}
        {section === "accounts" && isSystemAdmin && !denied && <AccountManagement currentUserId={user.id} />}
        {section === "archives" && isSystemAdmin && !denied && <ArchivedProjectManagement isSystemAdmin={isSystemAdmin} />}
        {section === "database" && isSystemAdmin && !denied && <DatabaseMaintenance />}
        {isSystemAdmin && !denied && section === "history" && <Panel title="操作紀錄" description=""><div className="flex items-center justify-between"><span className="text-sm">{isSystemAdmin ? "全部使用者" : "我的操作紀錄"}</span><Pending /></div><Empty icon={History} title="尚未接入操作紀錄" description="" /></Panel>}
        {isSystemAdmin && section === "resources" && <footer className="rounded-xl border border-border bg-card p-4"><div className="flex flex-wrap items-center justify-between gap-3"><div><p className="text-sm font-medium">{loading ? "讀取中…" : changed ? "有尚未儲存的變更" : "目前設定"}</p></div><div className="flex flex-wrap gap-2"><button type="button" onClick={reset} disabled={!canEdit || !changed} className={buttonClass}>取消變更</button><button type="button" onClick={save} disabled={!canEdit || !changed || invalidLimit} className={`${buttonClass} bg-primary text-primary-foreground`}>{saving ? "儲存中…" : "儲存設定"}</button></div></div>{error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}{notice && <p role="status" className="mt-2 text-xs text-muted-foreground">{notice}</p>}</footer>}
      </div>
    </div>
  </div>;
}

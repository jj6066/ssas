import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  AlertTriangle,
  Filter,
  MapPin,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { t } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import SiteMap from "@/components/sites/SiteMap";
import SitePropertiesFields, { createEmptySiteProperties, sitePropertiesPayload, validateSiteProperties } from "@/components/sites/SitePropertiesFields";
import { useToast } from "@/components/ui/use-toast";

const STATUS_META = {
  active: { label: "啟用中", className: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400", dot: "bg-emerald-500" },
  draft: { label: "草稿", className: "bg-amber-500/10 text-amber-700 dark:text-amber-400", dot: "bg-amber-500" },
  archived: { label: "已封存", className: "bg-muted text-muted-foreground", dot: "bg-muted-foreground" },
};

function formatNumber(value) {
  return new Intl.NumberFormat("zh-TW").format(Number(value || 0));
}

function formatDate(value) {
  if (!value) return "尚未分析";
  return new Intl.DateTimeFormat("zh-TW", { year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(value));
}

export default function Sites() {
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const [sites, setSites] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [selectedId, setSelectedId] = useState(null);
  const [mapFocus, setMapFocus] = useState({ siteId: null, sequence: 0 });
  const [dialogOpen, setDialogOpen] = useState(() => searchParams.get("create") === "1");
  const [creating, setCreating] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [form, setForm] = useState(createEmptySiteProperties);

  const load = async () => {
    setLoading(true);
    setLoadError("");
    try {
      const list = await api.entities.Site.list("-updated_date", 200);
      const next = (list || []).filter((site) => site.status !== "archived");
      setSites(next);
      setSelectedId((current) => current || next[0]?.id || null);
    } catch (error) {
      setSites([]);
      setLoadError(error.message || "無法連線至伺服器");
      toast({ title: "無法載入場址", description: error.message, variant: "destructive" });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (searchParams.get("create") !== "1") return;
    setDialogOpen(true);
    const nextSearchParams = new URLSearchParams(searchParams);
    nextSearchParams.delete("create");
    setSearchParams(nextSearchParams, { replace: true });
  }, [searchParams, setSearchParams]);

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    return sites.filter((site) => {
      const matchesQuery = !normalized
        || [site.name, site.address, site.city, site.district, site.road]
          .filter(Boolean)
          .some((value) => value.toLowerCase().includes(normalized));
      return matchesQuery && (statusFilter === "all" || site.status === statusFilter);
    });
  }, [sites, query, statusFilter]);

  const selected = sites.find((site) => site.id === selectedId) || filtered[0] || null;
  const selectedStatus = selected ? (STATUS_META[selected.status || "active"] || STATUS_META.active) : null;
  const canDeleteSelected = Boolean(
    selected
    && selected.status !== "archived"
    && ["owner", "admin"].includes(selected.membership_role)
  );

  const selectSite = (site) => {
    setSelectedId(site.id);
    setMapFocus((current) => ({ siteId: site.id, sequence: current.sequence + 1 }));
  };

  const handleCreate = async (event) => {
    event.preventDefault();
    const validationError = validateSiteProperties(form);
    if (validationError) {
      toast({ title: "請檢查地點資料", description: validationError, variant: "destructive" });
      return;
    }
    setCreating(true);
    try {
      const created = await api.entities.Site.create({
        ...sitePropertiesPayload(form),
        status: "draft",
      });
      toast({ title: "調查地點已建立", description: "已建立主要相機；請上傳來源影片建立第一個 Project。" });
      setDialogOpen(false);
      setForm(createEmptySiteProperties());
      setSelectedId(created?.id || null);
      await load();
    } catch (error) {
      toast({ title: "建立失敗", description: error.message, variant: "destructive" });
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await api.entities.Site.delete(deleteTarget.id);
      const next = sites.filter((site) => site.id !== deleteTarget.id);
      setSites(next);
      if (selectedId === deleteTarget.id) {
        setSelectedId(next.find((site) => site.status !== "archived")?.id || null);
      }
      toast({ title: "調查地點已刪除", description: `「${deleteTarget.name}」已從調查地點清單移除。` });
      setDeleteTarget(null);
    } catch (error) {
      toast({ title: "刪除失敗", description: error.message, variant: "destructive" });
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="space-y-4">
      <section className="flex flex-col gap-3 border-b border-border pb-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">調查地點</h1>
          <p className="mt-1 max-w-2xl text-xs leading-5 text-muted-foreground">
            選擇調查地點，進入 Project Calibration、專案分析或長期安全分析。
          </p>
        </div>
        <Button onClick={() => setDialogOpen(true)} className="self-start sm:self-auto">
          <Plus className="h-4 w-4" /> 新增調查地點
        </Button>
      </section>

      <div className="grid gap-4 xl:h-[calc(100vh-184px)] xl:min-h-[560px] xl:grid-rows-[minmax(0,1fr)_auto]">
        <div className="grid min-h-0 gap-4 xl:grid-cols-[minmax(0,1.9fr)_minmax(320px,0.72fr)]">
          <section className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div>
                <h2 className="text-sm font-semibold">調查地點地圖</h2>
                <p className="mt-0.5 text-[11px] text-muted-foreground">點擊地圖標記，右側清單會同步選取。</p>
              </div>
              <span className="text-xs font-medium text-muted-foreground">{sites.filter((site) => typeof site.latitude === "number" && typeof site.longitude === "number").length} 個定位點</span>
            </div>
            <div className="min-h-[340px] flex-1 p-3">
              <SiteMap
                sites={filtered}
                focusSiteId={mapFocus.siteId}
                focusSequence={mapFocus.sequence}
                onSelect={selectSite}
                className="h-full min-h-[340px] shadow-none"
              />
            </div>
          </section>

          <section className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-card shadow-soft">
            <div className="border-b border-border p-3">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold">調查地點清單</h2>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">選取後定位地圖</p>
                </div>
                <span className="text-xs font-semibold tabular-nums text-muted-foreground">{filtered.length} 筆</span>
              </div>
              <div className="mt-3 flex items-center gap-2">
                <div className="relative min-w-0 flex-1">
                  <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <Input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜尋地點" className="h-9 pl-9 text-xs" />
                </div>
                <Filter className="h-4 w-4 shrink-0 text-muted-foreground" />
                <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="h-9 rounded-md border border-input bg-card px-2 text-xs" aria-label="篩選場址狀態">
                  <option value="all">全部</option>
                  <option value="active">啟用中</option>
                  <option value="draft">草稿</option>
                </select>
              </div>
            </div>

            {loading ? (
              <div className="flex flex-1 items-center justify-center"><div className="h-8 w-8 animate-spin rounded-full border-4 border-muted border-t-primary" /></div>
            ) : loadError ? (
              <div className="flex flex-1 flex-col items-center justify-center px-5 text-center"><AlertTriangle className="h-9 w-9 text-destructive/60" /><p className="mt-3 text-sm font-semibold">無法載入調查地點</p><p className="mt-1 text-xs text-muted-foreground">{loadError}</p><Button onClick={load} variant="outline" className="mt-4">重新嘗試</Button></div>
            ) : filtered.length === 0 ? (
              <div className="flex flex-1 flex-col items-center justify-center px-5 text-center"><MapPin className="h-9 w-9 text-muted-foreground/40" /><p className="mt-3 text-sm font-semibold">找不到符合條件的地點</p></div>
            ) : (
              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2.5">
                {filtered.map((site) => {
                  const status = STATUS_META[site.status || "active"] || STATUS_META.active;
                  return (
                    <button
                      key={site.id}
                      type="button"
                      onClick={() => selectSite(site)}
                      className={cn(
                        "w-full rounded-lg border px-3 py-3 text-left transition-colors",
                        selected?.id === site.id ? "border-primary bg-primary/[0.06] shadow-sm" : "border-border bg-background hover:border-primary/35 hover:bg-muted/30"
                      )}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-semibold">{site.name}</p>
                        </div>
                        <span className={cn("inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold", status.className)} title="地點生命週期狀態">
                          <span className={cn("h-1.5 w-1.5 rounded-full", status.dot)} />{status.label}
                        </span>
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
                        <span className="rounded-full bg-muted px-2 py-0.5 font-semibold text-muted-foreground">Calibration 依 Project 設定</span>
                        <span>{formatNumber(site.project_count)} 個專案</span>
                        <span>{formatDate(site.last_analysis_date)}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </section>
        </div>

        {selected && (
          <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-2.5">
              <div className="flex min-w-0 items-center gap-3">
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-accent">地點屬性</p>
                  <h2 className="truncate font-display text-base font-bold">{selected.name}</h2>
                </div>
                <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold", selectedStatus.className)} title="地點生命週期狀態">
                  <span className={cn("h-1.5 w-1.5 rounded-full", selectedStatus.dot)} />{selectedStatus.label}
                </span>
              </div>
            </div>
            <div className="grid items-center gap-3 px-4 py-3 md:grid-cols-2 xl:grid-cols-[minmax(260px,1.5fr)_minmax(110px,0.7fr)_minmax(100px,0.6fr)_minmax(120px,0.75fr)_auto]">
              <div className="text-[11px]">
                <p className="text-muted-foreground">WGS84 座標</p>
                <p className="mt-1 font-mono font-semibold tabular-nums">{typeof selected.latitude === "number" ? selected.latitude.toFixed(6) : "未設定"}，{typeof selected.longitude === "number" ? selected.longitude.toFixed(6) : "未設定"}</p>
              </div>
              <div className="text-[11px]"><p className="text-muted-foreground">Project Calibration</p><p className="mt-1 font-semibold">各專案獨立 v1</p></div>
              <div className="text-[11px]"><p className="text-muted-foreground">專案分析</p><p className="mt-1 font-semibold tabular-nums">{formatNumber(selected.project_count)} 個</p></div>
              <div className="text-[11px]"><p className="text-muted-foreground">最近分析</p><p className="mt-1 font-semibold">{formatDate(selected.last_analysis_date)}</p></div>
              <div className="flex gap-2">
                <Link to={`/sites/${selected.id}`} className="inline-flex h-9 items-center justify-center gap-2 whitespace-nowrap rounded-md bg-primary px-4 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90">開啟工作區 <ArrowRight className="h-4 w-4" /></Link>
                {canDeleteSelected && (
                  <Button
                    type="button"
                    onClick={() => setDeleteTarget(selected)}
                    className="h-9 gap-2 px-3"
                    variant="destructive"
                    aria-label={`刪除 ${selected.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                    刪除
                  </Button>
                )}
              </div>
            </div>
          </section>
        )}
      </div>

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/40 p-4 backdrop-blur-sm">
          <div role="alertdialog" aria-modal="true" aria-labelledby="delete-site-title" className="w-full max-w-md rounded-xl border border-border bg-card shadow-float">
            <div className="p-5">
              <div className="flex h-11 w-11 items-center justify-center rounded-full bg-destructive/10 text-destructive">
                <Trash2 className="h-5 w-5" />
              </div>
              <h2 id="delete-site-title" className="mt-4 font-display text-lg font-semibold">刪除調查地點？</h2>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">
                確定刪除「{deleteTarget.name}」？刪除後將從調查地點清單移除。
              </p>
              <div className="mt-6 flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setDeleteTarget(null)} disabled={deleting}>取消</Button>
                <Button type="button" onClick={handleDelete} disabled={deleting}>
                  {deleting ? "刪除中..." : "確認刪除"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {dialogOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/40 p-4 backdrop-blur-sm">
          <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-border bg-card shadow-float">
            <div className="flex items-center justify-between border-b border-border px-5 py-4">
              <div>
                <h2 className="font-display text-lg font-semibold">新增調查地點</h2>
                <p className="mt-0.5 text-[11px] text-muted-foreground">建立可持續累積資料的道路位置。</p>
              </div>
              <button type="button" onClick={() => setDialogOpen(false)} className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="關閉">✕</button>
            </div>
            <form onSubmit={handleCreate} className="space-y-5 p-5">
              <SitePropertiesFields form={form} onChange={setForm} />
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>{t("action.cancel")}</Button>
                <Button type="submit" disabled={creating}>{creating ? "建立中..." : "建立調查地點"}</Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

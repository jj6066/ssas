import React, { useState, useEffect } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Crosshair, LayoutDashboard, FolderKanban, LineChart, Trash2 } from "lucide-react";
import { api } from "@/api/client";
import { cn } from "@/lib/utils";
import PagePlaceholder from "@/components/PagePlaceholder";
import SiteOverviewTab from "@/components/sites/SiteOverviewTab";
import SiteCalibrationEntry from "@/components/sites/SiteCalibrationEntry";
import SiteProjectsTab from "@/components/sites/SiteProjectsTab";
import SiteLongtermTab from "@/components/sites/SiteLongtermTab";
import { Button } from "@/components/ui/button";
import useSiteVideoTimeSettings from "@/hooks/useSiteVideoTimeSettings";
import { useToast } from "@/components/ui/use-toast";

const TABS = [
  { key: "overview", icon: LayoutDashboard, label: "地點總覽" },
  { key: "calibration", icon: Crosshair, label: "地點校正" },
  { key: "projects", icon: FolderKanban, label: "專案分析" },
  { key: "longterm", icon: LineChart, label: "長期安全分析" },
];

export default function SiteDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const [site, setSite] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [tab, setTab] = useState(() => {
    const requestedTab = searchParams.get("tab");
    return TABS.some((item) => item.key === requestedTab) ? requestedTab : "overview";
  });

  const [uploadBusy, setUploadBusy] = useState(false);
  const timeSetting = useSiteVideoTimeSettings(site?.id === id ? id : null, tab === "projects" && !loading);

  const loadSite = () => {
    setLoading(true);
    setError("");
    api.entities.Site.get(id)
      .then(setSite)
      .catch((requestError) => { setSite(null); setError(requestError.message || "無法載入調查地點"); })
      .finally(() => setLoading(false));
  };

  const openTab = (nextTab) => {
    setTab(nextTab);
    setSearchParams(nextTab === "overview" ? {} : { tab: nextTab }, { replace: true });
  };

  const canDelete = Boolean(
    site
    && site.status !== "archived"
    && ["owner", "admin"].includes(site.membership_role)
  );

  const handleDelete = async () => {
    if (!site) return;
    setDeleting(true);
    try {
      await api.entities.Site.delete(site.id);
      toast({ title: "調查地點已刪除", description: `「${site.name}」已從調查地點清單移除。` });
      navigate("/sites", { replace: true });
    } catch (requestError) {
      toast({ title: "刪除失敗", description: requestError.message || "無法刪除調查地點", variant: "destructive" });
    } finally {
      setDeleting(false);
    }
  };

  useEffect(() => { loadSite(); }, [id]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-8 h-8 border-4 border-muted border-t-primary rounded-full animate-spin" />
      </div>
    );
  }
  if (!site) {
    return <div className="space-y-4"><PagePlaceholder icon={LayoutDashboard} title="無法開啟調查地點" description={error || "此地點不存在，或您沒有存取權限。"} /><div className="flex justify-center gap-2"><Button variant="outline" onClick={() => navigate("/sites")}>返回清單</Button><Button onClick={loadSite}>重新嘗試</Button></div></div>;
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <button onClick={() => navigate("/sites")} className="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" /> 調查地點
          </button>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <h1 className="font-display text-2xl font-bold tracking-tight">{site.name}</h1>
            {tab === "projects" && <div className="flex flex-wrap items-center gap-2 text-sm">
              <label className="inline-flex items-center gap-2"><input type="checkbox" checked={timeSetting.checked} disabled={timeSetting.busy || uploadBusy || Boolean(timeSetting.error)} onChange={(event) => timeSetting.save(event.target.checked)} />自動辨識日期時間</label>
              {timeSetting.busy && <span role="status" className="text-xs text-muted-foreground">處理中…</span>}
              {timeSetting.error && <><span role="alert" className="text-xs text-destructive">{timeSetting.error}</span><button type="button" onClick={timeSetting.load} className="text-xs underline">重新讀取</button></>}
            </div>}
          </div>
          {site.address && <p className="mt-0.5 text-xs text-muted-foreground">{site.address}</p>}
        </div>
        <div className="flex max-w-full items-center gap-2">
          <nav className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-border bg-card p-1 shadow-soft">
            {TABS.map((tb) => {
            const Icon = tb.icon;
            return (
              <button
                key={tb.key}
                onClick={() => openTab(tb.key)}
                className={cn(
                  "flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition-colors",
                  tab === tb.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" /> {tb.label}
              </button>
            );
            })}
          </nav>
          {canDelete && (
            <Button type="button" variant="destructive" className="shrink-0 gap-2" onClick={() => setDeleteOpen(true)}>
              <Trash2 className="h-4 w-4" /> 刪除
            </Button>
          )}
        </div>
      </div>

      <div className="min-w-0">
          {tab === "overview" && <SiteOverviewTab site={site} onNavigate={openTab} onSiteUpdated={setSite} />}
          {tab === "calibration" && <SiteCalibrationEntry site={site} onNavigate={openTab} />}
          {tab === "projects" && <SiteProjectsTab site={site} uploadEnabled={timeSetting.ready} onUploadBusyChange={setUploadBusy} />}
          {tab === "longterm" && <SiteLongtermTab site={site} />}
      </div>

      {deleteOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/40 p-4 backdrop-blur-sm">
          <div role="alertdialog" aria-modal="true" aria-labelledby="delete-site-title" className="w-full max-w-md rounded-xl border border-border bg-card shadow-float">
            <div className="p-5">
              <div className="flex h-11 w-11 items-center justify-center rounded-full bg-destructive/10 text-destructive"><Trash2 className="h-5 w-5" /></div>
              <h2 id="delete-site-title" className="mt-4 font-display text-lg font-semibold">刪除調查地點？</h2>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">確定刪除「{site.name}」？刪除後將返回調查地點清單。</p>
              <div className="mt-6 flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setDeleteOpen(false)} disabled={deleting}>取消</Button>
                <Button type="button" variant="destructive" onClick={handleDelete} disabled={deleting}>{deleting ? "刪除中..." : "確認刪除"}</Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

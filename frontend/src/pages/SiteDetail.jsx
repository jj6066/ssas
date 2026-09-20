import React, { useState, useEffect } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, LayoutDashboard, FolderKanban, LineChart } from "lucide-react";
import { api } from "@/api/client";
import { cn } from "@/lib/utils";
import PagePlaceholder from "@/components/PagePlaceholder";
import SiteOverviewTab from "@/components/sites/SiteOverviewTab";
import SiteProjectsTab from "@/components/sites/SiteProjectsTab";
import SiteLongtermTab from "@/components/sites/SiteLongtermTab";
import { Button } from "@/components/ui/button";

const TABS = [
  { key: "overview", icon: LayoutDashboard, label: "地點總覽" },
  { key: "projects", icon: FolderKanban, label: "專案分析" },
  { key: "longterm", icon: LineChart, label: "長期安全分析" },
];

export default function SiteDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [site, setSite] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [tab, setTab] = useState(() => {
    const requestedTab = searchParams.get("tab");
    if (requestedTab === "calibration") return "projects";
    return TABS.some((item) => item.key === requestedTab) ? requestedTab : "overview";
  });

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
          </div>
          {site.address && <p className="mt-0.5 text-xs text-muted-foreground">{site.address}</p>}
        </div>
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
      </div>

      <div className="min-w-0">
          {tab === "overview" && <SiteOverviewTab site={site} onNavigate={openTab} onSiteUpdated={setSite} />}
          {tab === "projects" && <SiteProjectsTab site={site} />}
          {tab === "longterm" && <SiteLongtermTab site={site} />}
      </div>
    </div>
  );
}

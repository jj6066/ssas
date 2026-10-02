import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, FolderKanban, MapPinned, Spline, Video } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";

const number = (value) => new Intl.NumberFormat("zh-TW").format(Number(value || 0));
const date = (value) => value ? new Intl.DateTimeFormat("zh-TW", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "尚未分析";

export default function Dashboard() {
  const [sites, setSites] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = () => { setLoading(true); setError(""); api.entities.Site.list("-updated_date", 200).then(setSites).catch((reason) => setError(reason.message || "無法載入儀表板")).finally(() => setLoading(false)); };
  useEffect(() => { load(); }, []);
  const totals = useMemo(() => sites.reduce((sum, site) => ({ projects: sum.projects + Number(site.project_count || 0), videos: sum.videos + Number(site.video_count || 0), trajectories: sum.trajectories + Number(site.trajectory_count || 0) }), { projects: 0, videos: 0, trajectories: 0 }), [sites]);
  const cards = [
    { label: "調查地點", value: `${number(sites.length)} 個`, icon: MapPinned },
    { label: "分析專案", value: `${number(totals.projects)} 個`, icon: FolderKanban },
    { label: "影片", value: `${number(totals.videos)} 支`, icon: Video },
    { label: "車輛軌跡", value: `${number(totals.trajectories)} 條`, icon: Spline },
  ];
  return <div className="space-y-6">
    <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div><h1 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">儀表板</h1><p className="mt-1.5 text-sm text-muted-foreground">查看您個人中心內的調查地點與分析資料。</p></div><Button asChild><Link to="/sites"><MapPinned className="h-4 w-4" /> 前往調查地點</Link></Button></header>
    {loading ? <div className="flex justify-center py-24"><div className="h-8 w-8 animate-spin rounded-full border-4 border-muted border-t-primary" /></div> : error ? <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-5 py-12 text-center"><p className="font-semibold">無法載入儀表板</p><p className="mt-1 text-sm text-muted-foreground">{error}</p><Button variant="outline" onClick={load} className="mt-5">重新嘗試</Button></div> : <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(({ label, value, icon: Icon }) => <section key={label} className="rounded-xl border border-border bg-card p-5 shadow-soft"><Icon className="h-5 w-5 text-accent" /><p className="mt-4 font-display text-3xl font-bold">{value}</p><p className="mt-1 text-xs text-muted-foreground">{label}</p></section>)}</div>
      <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft"><div className="flex items-center justify-between border-b border-border px-5 py-4"><h2 className="font-display font-semibold">最近更新的調查地點</h2><Link to="/sites" className="inline-flex items-center gap-1 text-xs font-semibold text-primary">查看全部 <ArrowRight className="h-3.5 w-3.5" /></Link></div>{sites.length === 0 ? <div className="px-5 py-14 text-center"><MapPinned className="mx-auto h-9 w-9 text-muted-foreground/35" /><p className="mt-3 text-sm font-semibold">尚未建立調查地點</p><Button asChild variant="outline" className="mt-5"><Link to={{ pathname: "/sites", search: "?create=1" }}>建立第一個調查地點</Link></Button></div> : <div className="divide-y divide-border">{sites.slice(0, 6).map((site) => <Link key={site.id} to={`/sites/${site.id}`} className="grid gap-3 px-5 py-4 transition-colors hover:bg-muted/30 sm:grid-cols-[1fr_110px_130px] sm:items-center"><div><p className="font-semibold">{site.name}</p><p className="mt-1 text-xs text-muted-foreground">{site.address || "地址尚未設定"}</p></div><p className="text-xs"><strong>{number(site.project_count)}</strong> 個專案</p><p className="text-xs text-muted-foreground">{date(site.last_analysis_date)}</p></Link>)}</div>}</section>
    </>}
  </div>;
}

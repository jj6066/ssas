import React, { useRef, useState } from "react";
import { ArrowRight, Clock, Crosshair, FolderKanban, MapPin, SlidersHorizontal, Spline, X } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/use-toast";
import SiteMap from "./SiteMap";
import SiteGeographicMap from "./SiteGeographicMap";
import SiteTrackingModeField, { useSiteTrackingMode } from "./SiteTrackingModeField";
import SitePropertiesFields, { sitePropertiesPayload, siteToProperties, validateSiteProperties } from "./SitePropertiesFields";

const number = (value) => new Intl.NumberFormat("zh-TW").format(Number(value || 0));
const date = (value) => value ? new Intl.DateTimeFormat("zh-TW", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "尚未分析";
function InfoCard({ icon: Icon, label, value }) {
  return <div className="rounded-xl border border-border bg-card p-4 shadow-soft"><Icon className="h-4 w-4 text-accent" /><p className="mt-3 font-display text-xl font-bold">{value}</p><p className="mt-1 text-xs text-muted-foreground">{label}</p></div>;
}

export default function SiteOverviewTab({ site, onNavigate, onSiteUpdated }) {
  const { toast } = useToast();
  const [showGeographicMap, setShowGeographicMap] = useState(false);
  const [showProperties, setShowProperties] = useState(false);
  const [form, setForm] = useState(() => siteToProperties(site));
  const [initialForm, setInitialForm] = useState(() => siteToProperties(site));
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);
  const mode = useSiteTrackingMode(site.id, showProperties);
  const coordinates = typeof site.latitude === "number" && typeof site.longitude === "number" ? `${site.latitude.toFixed(6)}, ${site.longitude.toFixed(6)}` : null;
  const canEdit = ["owner", "admin", "analyst"].includes(site.membership_role);
  const fieldsDirty = JSON.stringify(form) !== JSON.stringify(initialForm);
  const dirty = fieldsDirty || mode.dirty;

  const openProperties = () => {
    const values = siteToProperties(site);
    setForm(values);
    setInitialForm(values);
    setShowProperties(true);
  };

  const closeProperties = () => {
    if (saving) return;
    if (dirty && !window.confirm("尚有未儲存的地點屬性，確定要關閉嗎？")) return;
    setShowProperties(false);
  };

  const saveProperties = async (event) => {
    event.preventDefault();
    if (saveLock.current || !canEdit || !dirty) return;
    const validationError = fieldsDirty ? validateSiteProperties(form) : "";
    if (validationError) {
      toast({ title: "請檢查地點資料", description: validationError, variant: "destructive" });
      return;
    }
    saveLock.current = true;
    setSaving(true);
    const errors = [];
    const saved = [];
    try {
      if (fieldsDirty) {
        try {
          const updated = await api.entities.Site.update(site.id, sitePropertiesPayload(form, { clearEmptyNumbers: true }));
          const values = siteToProperties(updated);
          setForm(values);
          setInitialForm(values);
          onSiteUpdated?.(updated);
          saved.push("地點資料");
        } catch (error) { errors.push(`地點資料：${error.message}`); }
      }
      if (mode.dirty) {
        try { await mode.save(); saved.push("跟蹤模式"); }
        catch (error) { errors.push(`跟蹤模式：${error.message}`); }
      }
      if (errors.length) {
        toast({ title: saved.length ? `${saved.join("、")}已儲存，其餘儲存失敗` : "儲存失敗",
          description: errors.join("；"), variant: "destructive" });
      } else {
        setShowProperties(false);
        toast({ title: "地點屬性已更新", description: `${saved.join("、")}已儲存。` });
      }
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  };
  return <div className="space-y-6">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <button type="button" onClick={() => setShowGeographicMap(true)} className="rounded-xl border border-border bg-card p-4 text-left shadow-soft transition-colors hover:border-primary/40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"><MapPin className="h-4 w-4 text-accent" /><p className="mt-3 font-display text-xl font-bold">地理位置</p><p className="mt-1 text-xs text-muted-foreground">周邊路網與正北方位</p></button>
      <InfoCard icon={FolderKanban} label="分析專案" value={`${number(site.project_count)} 個`} />
      <InfoCard icon={Spline} label="車輛軌跡" value={`${number(site.trajectory_count)} 條`} />
      <InfoCard icon={Clock} label="最近分析" value={date(site.last_analysis_date)} />
    </div>

    <div className="grid gap-4 sm:grid-cols-3">
      <button type="button" onClick={openProperties} className="rounded-xl border border-border bg-card p-5 text-left shadow-soft transition-colors hover:border-primary/40"><SlidersHorizontal className="h-5 w-5 text-accent" /><p className="mt-3 font-semibold">地點屬性</p><p className="mt-1 text-xs text-muted-foreground">查看或修改建立調查地點時填寫的資料。</p><span className="mt-4 inline-flex items-center gap-1 text-xs font-semibold text-primary">{canEdit ? "查看與修改" : "查看屬性"} <ArrowRight className="h-3.5 w-3.5" /></span></button>
      <button onClick={() => onNavigate?.("calibration")} className="rounded-xl border border-border bg-card p-5 text-left shadow-soft transition-colors hover:border-primary/40"><Crosshair className="h-5 w-5 text-accent" /><p className="mt-3 font-semibold">地點校正</p><p className="mt-1 text-xs text-muted-foreground">設定此地點相機的 LT／RT／LB／RB；各分析專案共用同一份校正。</p><span className="mt-4 inline-flex items-center gap-1 text-xs font-semibold text-primary">開啟地點校正 <ArrowRight className="h-3.5 w-3.5" /></span></button>
      <button onClick={() => onNavigate?.("projects")} className="rounded-xl border border-border bg-card p-5 text-left shadow-soft transition-colors hover:border-primary/40"><FolderKanban className="h-5 w-5 text-accent" /><p className="mt-3 font-semibold">分析專案</p><p className="mt-1 text-xs text-muted-foreground">一個 Project 對應一支來源影片、一份 Calibration 與一套目前結果。</p><span className="mt-4 inline-flex items-center gap-1 text-xs font-semibold text-primary">查看專案 <ArrowRight className="h-3.5 w-3.5" /></span></button>
    </div>

    <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft">
      <div className="border-b border-border px-5 py-4"><h3 className="font-display font-semibold">地點位置</h3><p className="mt-1 text-xs text-muted-foreground">中心座標採 WGS84；未設定時不推測位置。</p></div>
      {coordinates ? <SiteMap sites={[site]} onSelect={() => {}} className="h-[clamp(300px,42vh,420px)] rounded-none border-0 shadow-none" /> : <div className="flex h-[clamp(300px,42vh,420px)] flex-col items-center justify-center overflow-hidden bg-muted/20 text-center"><MapPin className="h-8 w-8 text-muted-foreground/40" /><p className="mt-3 text-sm font-semibold">尚未設定中心座標</p><p className="mt-1 text-xs text-muted-foreground">請在地點資料中填入 WGS84 緯度與經度。</p></div>}
    </section>

    {showGeographicMap && <SiteGeographicMap key={site.id} site={site} open={showGeographicMap} onOpenChange={setShowGeographicMap} />}

    {showProperties && (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/40 p-4 backdrop-blur-sm" onClick={closeProperties}>
        <section role="dialog" aria-modal="true" aria-labelledby="site-properties-title" className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-border bg-card shadow-float" onClick={(event) => event.stopPropagation()}>
          <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border bg-card px-5 py-4">
            <div><div className="flex items-center gap-2"><SlidersHorizontal className="h-4 w-4 text-accent" /><h3 id="site-properties-title" className="font-display font-semibold">地點屬性</h3></div><p className="mt-1 text-[11px] text-muted-foreground">{canEdit ? "瀏覽或修改調查地點資料。" : "您目前只有瀏覽權限。"}</p></div>
            <button type="button" onClick={closeProperties} disabled={saving} className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50" aria-label="關閉地點屬性"><X className="h-4 w-4" /></button>
          </div>
          <form onSubmit={saveProperties} className="space-y-5 p-5">
            <SiteTrackingModeField mode={mode} disabled={!canEdit || saving} />
            <SitePropertiesFields form={form} onChange={setForm} disabled={!canEdit || saving} />
            <div className="flex justify-end gap-2 border-t border-border pt-4">
              <Button type="button" variant="outline" onClick={closeProperties} disabled={saving}>{canEdit ? "取消" : "關閉"}</Button>
              {canEdit && <Button type="submit" disabled={saving || !dirty}>{saving ? "儲存中..." : "儲存修改"}</Button>}
            </div>
          </form>
        </section>
      </div>
    )}
  </div>;
}

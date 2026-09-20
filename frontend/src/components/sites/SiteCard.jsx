import React from "react";
import { Link } from "react-router-dom";
import { MapPin, Film, Clock, FolderKanban, Spline, ArrowRight } from "lucide-react";
import { t } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const STATUS_STYLE = {
  active: "bg-chart-4/10 text-chart-4",
  draft: "bg-muted text-muted-foreground",
  archived: "bg-muted text-muted-foreground",
};

export default function SiteCard({ site }) {
  const status = site.status || "active";
  return (
    <div className="flex flex-col rounded-xl border border-border bg-card p-5 shadow-soft hover:shadow-card transition-shadow">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-display text-lg font-semibold truncate">{site.name}</h3>
          {site.address && (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground truncate">
              <MapPin className="h-3.5 w-3.5 shrink-0" /> {site.address}
            </p>
          )}
        </div>
        <span className={cn("shrink-0 rounded-full px-2.5 py-1 text-xs font-medium", STATUS_STYLE[status])}>
          {t(`status.${status === "active" ? "active" : status === "draft" ? "draft" : "archived"}`)}
        </span>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
        <Stat icon={Film} label={t("sites.col.videos")} value={site.video_count ?? 0} />
        <Stat icon={Clock} label={t("sites.col.hours")} value={`${site.analysis_hours ?? 0} ${t("common.unit.hours")}`} />
        <Stat icon={FolderKanban} label={t("sites.col.projects")} value={site.project_count ?? 0} />
        <Stat icon={Spline} label={t("sites.col.trajectories")} value={site.trajectory_count ?? 0} />
      </div>

      {site.last_analysis_date && (
        <p className="mt-3 text-xs text-muted-foreground">
          {t("sites.col.lastAnalysis")}：{site.last_analysis_date}
        </p>
      )}

      <div className="mt-5 pt-4 border-t border-border">
        <Link
          to={`/sites/${site.id}`}
          className="inline-flex items-center gap-1.5 text-sm font-semibold text-primary hover:gap-2.5 transition-all"
        >
          {t("sites.enter")} <ArrowRight className="h-4 w-4" />
        </Link>
      </div>
    </div>
  );
}

function Stat({ icon: Icon, label, value }) {
  return (
    <div className="flex items-center gap-2">
      <Icon className="h-4 w-4 text-muted-foreground shrink-0" />
      <div className="min-w-0">
        <p className="text-[11px] text-muted-foreground">{label}</p>
        <p className="font-semibold truncate">{value}</p>
      </div>
    </div>
  );
}
import React, { useState } from "react";
import {
  Activity,
  CarFront,
  Crosshair,
  FileBarChart,
  LineChart,
  MapPinned,
  Route,
} from "lucide-react";
import { cn } from "@/lib/utils";
import AnalysisOverview from "./project/AnalysisOverview";
import VideoTrajectory from "./project/VideoTrajectory";
import TrafficAnalysis from "./project/TrafficAnalysis";
import ConflictAnalysis from "./project/ConflictAnalysis";
import ConflictZones from "./project/ConflictZones";
import SurrogateSafety from "./project/SurrogateSafety";
import AnalysisReport from "./project/AnalysisReport";

const TABS = [
  { key: "overview", icon: Activity, label: "分析總覽" },
  { key: "video", icon: Route, label: "車輛軌跡" },
  { key: "traffic", icon: LineChart, label: "交通分析" },
  { key: "conflicts", icon: CarFront, label: "安全衝突" },
  { key: "conflict-zones", icon: MapPinned, label: "衝突區域" },
  { key: "surrogate", icon: LineChart, label: "替代安全指標" },
  { key: "report", icon: FileBarChart, label: "分析報告" },
];

export default function ProjectWorkspace({ site, project, onEditCalibration }) {
  const [tab, setTab] = useState("overview");
  const [conflictTarget, setConflictTarget] = useState(null);

  const openConflictEvidence = (eventId) => {
    setConflictTarget({ id: eventId, requestId: Date.now() });
    setTab("conflicts");
  };

  return (
    <div className="space-y-5">
      <nav aria-label="專案分析結果" className="flex flex-wrap gap-1 rounded-xl border border-border bg-card p-1.5 shadow-soft">
        {TABS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={cn(
                "flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                tab === item.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              <Icon className="h-4 w-4" /> {item.label}
            </button>
          );
        })}
        <span className="mx-1 hidden w-px bg-border sm:block" />
        <button onClick={onEditCalibration} className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
          <Crosshair className="h-4 w-4" /> Calibration v1
        </button>
      </nav>

      {tab === "overview" && <AnalysisOverview project={project} onOpenTab={setTab} />}
      {tab === "video" && <VideoTrajectory project={project} />}
      {tab === "traffic" && <TrafficAnalysis project={project} site={site} />}
      {tab === "conflicts" && <ConflictAnalysis project={project} targetEvent={conflictTarget} />}
      {tab === "conflict-zones" && <ConflictZones project={project} onOpenConflict={openConflictEvidence} />}
      {tab === "surrogate" && <SurrogateSafety project={project} onOpenConflict={openConflictEvidence} />}
      {tab === "report" && <AnalysisReport project={project} site={site} />}
    </div>
  );
}

import React, { useMemo, useState } from "react";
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
import BirdEyeBackgroundSelector from "./project/BirdEyeBackgroundSelector";
import { selectBirdEyeBackground } from "@/lib/birdEyeBackgrounds";
import AnalysisOverview from "./project/AnalysisOverview";
import VideoTrajectory from "./project/VideoTrajectory";
import TrafficAnalysis from "./project/TrafficAnalysis";
import ConflictAnalysis from "./project/ConflictAnalysis";
import ConflictZones from "./project/ConflictZones";
import SurrogateSafety from "./project/SurrogateSafety";
import AnalysisReport from "./project/AnalysisReport";
import SumoSimulation from "./project/SumoSimulation";
import SumoExportButton from "./project/SumoExportButton";
import VissimExportButton from "./project/VissimExportButton";

const TABS = [
  { key: "overview", icon: Activity, label: "分析總覽" },
  { key: "video", icon: Route, label: "車輛軌跡" },
  { key: "traffic", icon: LineChart, label: "交通分析" },
  { key: "conflicts", icon: CarFront, label: "安全衝突" },
  { key: "conflict-zones", icon: MapPinned, label: "衝突區域" },
  { key: "surrogate", icon: LineChart, label: "替代安全指標" },
  { key: "sumo", icon: Route, label: "SUMO 實驗" },
  { key: "report", icon: FileBarChart, label: "分析報告" },
];

export default function ProjectWorkspace({ site, project, onEditCalibration }) {
  const [background, setBackground] = useState("aerial");
  const displayProject = useMemo(() => {
    const selected = selectBirdEyeBackground(project, background);
    return {
      ...project,
      aerialmapUrl: selected.imageUrl,
      streams: { ...project.streams, aerial: selected.streams },
      birdEyeStyle: selected.key,
      birdEyeLabel: selected.label,
      onBirdEyeStyleChange: setBackground,
    };
  }, [project, background]);
  const [overviewControls, setOverviewControls] = useState(null);
  const [tab, setTab] = useState("overview");
  const [conflictTarget, setConflictTarget] = useState(null);

  const openConflictEvidence = (eventId) => {
    setConflictTarget({ id: eventId, requestId: Date.now() });
    setTab("conflicts");
  };

  return (
    <div className="space-y-5">
      <section aria-label={project.name} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-4 shadow-soft">
        <h2 className="text-sm font-semibold">{project.name}</h2>
        <div className="grid w-full grid-cols-2 gap-3 sm:w-auto">
          <SumoExportButton key={`sumo-${project.run || "no-run"}`} runId={project.run} />
          <VissimExportButton key={`vissim-${project.run || "no-run"}`} runId={project.run} />
        </div>
      </section>
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-1.5 shadow-soft">
      <nav aria-label="專案分析結果" className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto whitespace-nowrap">
        {TABS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={cn(
                "flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                tab === item.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              <Icon className="h-4 w-4" /> {item.label}
            </button>
          );
        })}
        <span className="mx-1 hidden h-8 w-px shrink-0 bg-border sm:block" />
        <button onClick={onEditCalibration} className="flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
          <Crosshair className="h-4 w-4" /> Calibration v1
        </button>
      </nav>
      <div ref={setOverviewControls} className={tab === "overview" ? "max-w-full shrink-0" : "hidden"} />
      {["video", "traffic", "conflicts", "conflict-zones"].includes(tab) && <BirdEyeBackgroundSelector project={displayProject} compact />}
      </div>

      {tab === "overview" && <AnalysisOverview project={displayProject} onOpenTab={setTab} controlsTarget={overviewControls} />}
      {tab === "video" && <VideoTrajectory project={displayProject} />}
      {tab === "traffic" && <TrafficAnalysis project={displayProject} site={site} />}
      {tab === "conflicts" && <ConflictAnalysis project={displayProject} targetEvent={conflictTarget} />}
      {tab === "conflict-zones" && <ConflictZones project={displayProject} onOpenConflict={openConflictEvidence} />}
      {tab === "surrogate" && <SurrogateSafety project={project} onOpenConflict={openConflictEvidence} />}
      {tab === "sumo" && <SumoSimulation key={project.run || "no-run"} project={project} />}
      {tab === "report" && <AnalysisReport project={project} site={site} />}
    </div>
  );
}

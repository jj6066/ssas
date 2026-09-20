import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Crosshair } from "lucide-react";
import { api } from "@/api/client";
import PagePlaceholder from "@/components/PagePlaceholder";
import SiteCalibrationTab from "@/components/sites/SiteCalibrationTab";
import { Button } from "@/components/ui/button";

export default function ProjectCalibration() {
  const { siteId, projectId } = useParams();
  const navigate = useNavigate();
  const [state, setState] = useState({ loading: true, site: null, calibration: null, projectVideo: null, error: "" });

  useEffect(() => {
    let active = true;
    Promise.all([
      api.entities.Site.get(siteId),
      api.request(`/api/projects/${projectId}/calibration`),
      api.request(`/api/sites/${siteId}/project-videos`),
    ]).then(([site, calibration, projectVideos]) => {
      if (!active) return;
      const projectVideo = projectVideos.find((video) => video.project_id === projectId) || null;
      setState({ loading: false, site, calibration, projectVideo, error: "" });
    }).catch((error) => {
      if (!active) return;
      setState({ loading: false, site: null, calibration: null, projectVideo: null, error: error.message || "無法載入 Project Calibration" });
    });
    return () => { active = false; };
  }, [projectId, siteId]);

  if (state.loading) {
    return <div className="flex items-center justify-center py-24"><div className="h-8 w-8 animate-spin rounded-full border-4 border-muted border-t-primary" /></div>;
  }

  if (!state.site || !state.calibration) {
    return <div className="space-y-4"><PagePlaceholder icon={Crosshair} title="無法開啟 Project Calibration" description={state.error} /><div className="flex justify-center"><Button onClick={() => navigate(`/sites/${siteId}?tab=projects`)}>返回專案影片</Button></div></div>;
  }

  return <div className="space-y-4">
    <header className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
      <div>
        <button type="button" onClick={() => navigate(`/sites/${siteId}?tab=projects`)} className="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" /> 專案影片
        </button>
        <div className="mt-1 flex items-center gap-2"><Crosshair className="h-5 w-5 text-accent" /><h1 className="font-display text-2xl font-bold tracking-tight">Project Calibration v1</h1></div>
        <p className="mt-1 text-xs text-muted-foreground">{state.calibration.project_name} · 每個 Project 永遠只有這一份 Calibration</p>
      </div>
      {state.calibration.current_run_id && <Button variant="outline" onClick={() => navigate(`/sites/${siteId}/projects/${state.calibration.source_video_artifact_id}`)}>查看目前分析結果</Button>}
    </header>
    <SiteCalibrationTab site={state.site} initialCalibration={state.calibration} projectVideo={state.projectVideo} />
  </div>;
}

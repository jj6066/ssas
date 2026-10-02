import React, { useEffect, useState } from "react";
import { Crosshair, Loader2 } from "lucide-react";
import { api } from "@/api/client";
import PagePlaceholder from "@/components/PagePlaceholder";
import { calibrationReferenceVideo, siteCalibrationSnapshot } from "@/lib/siteCalibrationEntry";
import SiteCalibrationTab from "./SiteCalibrationTab";

const actionClass = "inline-flex h-10 items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90";

export default function SiteCalibrationEntry({ site, onNavigate }) {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState({ loading: true, calibration: null, projectVideo: null, error: "" });

  useEffect(() => {
    let active = true;
    setState({ loading: true, calibration: null, projectVideo: null, error: "" });
    const load = async () => {
      try {
        const videos = await api.request(`/api/sites/${site.id}/project-videos`);
        const projectVideo = calibrationReferenceVideo(site, videos);
        const calibration = projectVideo
          ? await api.request(`/api/projects/${projectVideo.project_id}/calibration`)
          : siteCalibrationSnapshot(site);
        if (site.calibration_id && calibration.calibration_id !== site.calibration_id) {
          throw new Error("地點校正已更新，請重新載入此地點後再試。");
        }
        if (active) setState({ loading: false, calibration, projectVideo, error: "" });
      } catch (error) {
        if (active) setState({ loading: false, calibration: null, projectVideo: null, error: error.message || "無法載入地點校正" });
      }
    };
    load();
    return () => { active = false; };
  }, [site, retry]);

  if (state.loading) {
    return <div className="flex justify-center py-20"><Loader2 className="h-7 w-7 animate-spin text-primary" aria-label="載入地點校正" /></div>;
  }
  if (state.error) {
    return <div className="space-y-4"><PagePlaceholder icon={Crosshair} title="無法開啟地點校正" description={state.error} /><div className="flex justify-center"><button type="button" className={actionClass} onClick={() => setRetry((value) => value + 1)}>重新嘗試</button></div></div>;
  }
  if (!state.calibration.calibration_id && !state.projectVideo) {
    return <div className="space-y-4"><PagePlaceholder icon={Crosshair} title="尚未設定地點校正" description="請先上傳一支來源影片作為校正參考；同一地點相機的校正由各分析專案共用。" /><div className="flex justify-center"><button type="button" className={actionClass} onClick={() => onNavigate("projects")}>上傳來源影片</button></div></div>;
  }
  const referenceVideo = state.projectVideo || {
    thumbnail_artifact_id: site.reference_video_thumbnail_artifact_id,
  };
  return <div className="space-y-4">
    <header><h3 className="font-display text-lg font-bold">地點校正</h3><p className="mt-1 text-sm text-muted-foreground">此地點相機的固定校正由各分析專案共用，不屬於單一 Project。</p></header>
    {!state.projectVideo && <div className="rounded-lg border border-border bg-muted/20 px-4 py-3 text-xs text-muted-foreground">目前顯示已儲存的地點校正。若要編輯，請先在專案分析上傳可用的來源影片。</div>}
    <SiteCalibrationTab
      key={`${site.id}:${state.calibration.calibration_id}:${state.calibration.project_id || "site"}`}
      site={site}
      initialCalibration={state.calibration}
      projectVideo={referenceVideo}
      autoRequestAnalysis={false}
      readOnly={!state.projectVideo || !["owner", "admin", "analyst"].includes(site.membership_role)}
    />
  </div>;
}

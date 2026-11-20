import { runMediaUrls } from "./runStreams.js";

export function buildBirdEyeBackgrounds(casename, runId, aerialmapId, artifacts = []) {
  const runArtifacts = artifacts.filter((item) => item.run_id === runId);
  const network = runArtifacts
    .filter((item) => item.artifact_type === "sumo_network_image" && item.content_url)
    .sort((a, b) => Number(b.version || 0) - Number(a.version || 0)
      || String(b.created_at || "").localeCompare(String(a.created_at || "")))[0];
  return {
    aerial: {
      key: "aerial", label: "模擬空拍圖",
      imageUrl: aerialmapId ? `/api/artifacts/${aerialmapId}/content` : "",
      streams: runMediaUrls(casename, runId, "aerial", runArtifacts),
    },
    sumo: {
      key: "sumo", label: "SUMO style 路網圖",
      imageUrl: network?.content_url || "",
      streams: runMediaUrls(casename, runId, "sumo", runArtifacts),
    },
  };
}

export function selectBirdEyeBackground(project, key) {
  const backgrounds = project.birdEyeBackgrounds;
  if (backgrounds?.[key]?.imageUrl) return backgrounds[key];
  return backgrounds?.aerial || {
    key: "aerial", label: "模擬空拍圖",
    imageUrl: project.aerialmapUrl || "", streams: project.streams?.aerial || [],
  };
}

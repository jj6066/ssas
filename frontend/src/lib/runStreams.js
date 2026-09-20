const STREAM_KINDS = new Set(["tracking"]);
const STREAM_HLS_ARTIFACT_TYPES = Object.freeze({
  tracking: "tracking_overlay_hls",
});

function streamOrigin() {
  const configured = String(import.meta.env?.VITE_STREAM_ORIGIN || "").trim();
  if (configured) return configured.replace(/\/$/, "");
  if (window.location.protocol === "http:") return `http://${window.location.hostname}:8088`;
  return window.location.origin.replace(/\/$/, "");
}

export function runHlsUrl(casename, runId, kind) {
  const origin = streamOrigin();
  if (!origin || !casename || !runId || !STREAM_KINDS.has(kind)) return "";
  return `${origin}/hls/${encodeURIComponent(casename)}/${encodeURIComponent(runId)}/${kind}/index.m3u8`;
}

export function runMediaUrls(casename, runId, kind, artifacts = []) {
  if (!STREAM_KINDS.has(kind)) return [];
  const hlsArtifactType = STREAM_HLS_ARTIFACT_TYPES[kind];
  const origin = streamOrigin();
  const hlsUrls = artifacts
    .filter((artifact) => artifact.artifact_type === hlsArtifactType && artifact.stream_path && origin)
    .sort((left, right) => {
      const version = Number(right.version || 0) - Number(left.version || 0);
      return version || String(right.created_at || "").localeCompare(String(left.created_at || ""));
    })
    .map((artifact) => `${origin}${artifact.stream_path}`);
  return [...new Set([...hlsUrls, runHlsUrl(casename, runId, kind)].filter(Boolean))];
}

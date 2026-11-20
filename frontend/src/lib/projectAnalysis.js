import { api } from "@/api/client";
import { resolveAnalysisJob } from "./analysisJobTracking.js";

export async function hydrateReplacementAnalysis(result) {
  return resolveAnalysisJob(result, (path) => api.request(path));
}

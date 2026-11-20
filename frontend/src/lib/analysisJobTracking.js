// Remember only job identity. Status and errors always come from the authorized API.
const remembered = new Map();
const storageKey = (projectId) => `ssas:analysis-job:${projectId}`;

export function rememberAnalysisJob(projectId, jobId) {
  if (!projectId || !jobId) return;
  remembered.set(projectId, jobId);
  try { window.sessionStorage.setItem(storageKey(projectId), jobId); } catch { /* Memory tracking remains available. */ }
}

export function rememberedAnalysisJob(projectId) {
  if (!projectId) return null;
  try { return remembered.get(projectId) || window.sessionStorage.getItem(storageKey(projectId)); }
  catch { return remembered.get(projectId) || null; }
}

export async function resolveAnalysisJob(result, request) {
  const projectId = result.project?.project_id;
  const candidates = [result.latest_analysis_job, result.pending_analysis_job, result.analysis_job].filter(Boolean);
  const ids = new Set(candidates.map((job) => job.id));
  const savedId = rememberedAnalysisJob(projectId);
  if (savedId) ids.add(savedId);
  const calibrationId = result.calibration_job?.analysis_job_id;
  if (calibrationId) ids.add(calibrationId);
  const jobs = await Promise.all([...ids].map((id) => request(`/api/analysis-jobs/${id}`)));
  const job = jobs.filter((item) => item.project_id === projectId)
    .sort((a, b) => String(b.queued_at || "").localeCompare(String(a.queued_at || "")))[0];
  if (!job) return result;
  rememberAnalysisJob(projectId, job.id);
  return { ...result, latest_analysis_job: job };
}

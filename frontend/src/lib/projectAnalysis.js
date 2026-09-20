import { api } from "@/api/client";

export async function hydrateReplacementAnalysis(result) {
  const replacementJobId = result?.calibration_job?.analysis_job_id;
  if (!replacementJobId) return result;
  if (result.analysis_job?.id === replacementJobId || result.pending_analysis_job?.id === replacementJobId) return result;
  try {
    const replacementJob = await api.request(`/api/analysis-jobs/${replacementJobId}`);
    return {
      ...result,
      pending_analysis_job: replacementJob,
      pending_run: result.pending_run || (replacementJob.run_id ? {
        id: replacementJob.run_id,
        status: replacementJob.run_status,
        calibration_id: result.project?.calibration_id,
      } : null),
    };
  } catch {
    return result;
  }
}

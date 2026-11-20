export function mayFollowCalibration(calibration, submittedJobId) {
  return Boolean(submittedJobId
    && calibration.latest_job?.id === submittedJobId
    && calibration.latest_job.status === "completed");
}

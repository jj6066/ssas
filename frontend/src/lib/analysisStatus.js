export const ANALYSIS_STAGE_LABELS = {
  pipeline_preflight: "檢查分析環境與輸入",
  track_oc: "車輛偵測與軌跡追蹤",
  verify: "軌跡與車輛 ID 驗證",
  physical_time: "建立物理時間軌跡",
  physical_kinematics: "計算物理運動學",
  traffic_analysis: "交通運行分析",
  ttc: "TTC 計算",
  conflicts: "建立候選衝突事件",
  conflict_geometry: "衝突點幾何驗證",
  pet: "PET 計算",
  ppet: "PPET 計算",
  sgap: "SGAP 計算",
  tgap: "TGAP 計算",
  drac: "DRAC 計算",
  mdrac: "MDRAC 計算",
  br: "BR 計算",
  candidate_descriptions: "產生事件計算說明",
  report_artifacts: "產生分析報告",
  run_manifest: "建立輸出清單與校驗碼",
  pipeline_audit: "最終完整性稽核",
};

export const ANALYSIS_STAGE_TOTAL = Object.keys(ANALYSIS_STAGE_LABELS).length;

export function latestStages(stages = []) {
  const byName = new Map();
  for (const stage of stages || []) byName.set(stage.name, stage);
  return [...byName.values()].sort(
    (left, right) => Number(left.sequence || 0) - Number(right.sequence || 0)
      || left.name.localeCompare(right.name),
  );
}

export function analysisProgress(stages = []) {
  const latest = latestStages(stages);
  const completed = latest.filter((stage) => ["succeeded", "skipped"].includes(stage.status)).length;
  const current = latest.find((stage) => stage.status === "running")
    || [...latest].reverse().find((stage) => ["succeeded", "skipped"].includes(stage.status))
    || null;
  return { latest, completed, current };
}

export function latestAnalysisJob(result) {
  return result?.latest_analysis_job || result?.pending_analysis_job || result?.analysis_job;
}

export function analysisViewStatus(result) {
  const calibrationJob = result?.calibration_job;
  const calibrationStatus = result?.project?.calibration_status;
  const job = latestAnalysisJob(result);
  const runStatus = result?.run?.status;
  const hasExistingResult = Number(result?.track_count || 0) > 0
    || ["qa_required", "approved"].includes(runStatus);
  if (["queued", "processing"].includes(calibrationJob?.status)) {
    return hasExistingResult ? "calibration_processing_ready" : "calibration_processing";
  }
  if (["failed", "cancelled"].includes(calibrationJob?.status) && hasExistingResult) {
    return "calibration_failed_ready";
  }
  if (calibrationStatus && calibrationStatus !== "active" && !hasExistingResult) {
    if (["failed", "cancelled"].includes(calibrationJob?.status)) return "calibration_failed";
    return "calibration_required";
  }
  if (!job) {
    if (result?.run && hasExistingResult) {
      return "legacy_ready";
    }
    return "unavailable";
  }
  // A dependent recalculation reuses the existing Run and temporarily moves
  // it back to `processing`.  Keep the already published result accessible
  // while that background job runs instead of replacing the workspace with
  // the initial-analysis progress screen.
  if (hasExistingResult && ["queued", "running"].includes(job.status)) return "recalculating_ready";
  if (hasExistingResult && ["failed", "cancelled"].includes(job.status)) return "recalculation_failed_ready";
  if (["queued", "running", "failed", "cancelled"].includes(job.status)) return job.status;
  if (job.status === "succeeded") {
    if (runStatus === "approved") return "approved";
    if (runStatus === "qa_required") return "qa_required";
    return "inconsistent";
  }
  return "checking";
}

export function analysisStatusLabel(status) {
  return {
    uploading: "影片上傳中",
    initializing: "建立分析工作",
    calibration_required: "等待設定 Calibration",
    calibration_processing: "Calibration 轉換中",
    calibration_failed: "Calibration 轉換失敗",
    calibration_processing_ready: "顯示目前結果，Calibration 轉換中",
    calibration_failed_ready: "顯示目前結果，Calibration 未更新",
    checking: "讀取分析狀態",
    unavailable: "無法取得分析狀態",
    queued: "已上傳，等待分析",
    running: "完整分析中",
    qa_required: "分析完成，待人工 QA",
    approved: "分析完成，已核准",
    legacy_ready: "既有分析結果",
    recalculating_ready: "顯示目前結果，背景重新計算中",
    recalculation_failed_ready: "顯示目前結果，重新計算未完成",
    failed: "分析失敗",
    cancelled: "分析已取消",
    inconsistent: "分析狀態異常",
  }[status] || "讀取分析狀態";
}

export function analysisIsReady(status) {
  return ["qa_required", "approved", "legacy_ready", "recalculating_ready", "recalculation_failed_ready", "calibration_processing_ready", "calibration_failed_ready"].includes(status);
}

export function analysisIsTerminal(status) {
  return ["calibration_required", "calibration_failed", "qa_required", "approved", "legacy_ready", "recalculating_ready", "recalculation_failed_ready", "calibration_processing_ready", "calibration_failed_ready", "failed", "cancelled", "inconsistent"].includes(status);
}

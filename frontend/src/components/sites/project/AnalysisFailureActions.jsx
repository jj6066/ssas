import React, { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { rememberAnalysisJob } from "@/lib/analysisJobTracking";
import { analysisViewStatus, latestAnalysisJob } from "@/lib/analysisStatus";

export default function AnalysisFailureActions({ site, result, onRefresh, onDeleted, showDelete = true }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const job = latestAnalysisJob(result);
  const unavailable = analysisViewStatus(result) === "unavailable";
  if (!unavailable && !["failed", "cancelled"].includes(job?.status)) return null;
  const projectId = result.project?.project_id;
  const canRetry = ["owner", "admin", "analyst"].includes(site.membership_role);
  const canDelete = ["owner", "admin"].includes(site.membership_role);
  const runAction = async (method) => {
    if (submitting.current || !projectId) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await api.request(`/api/projects/${projectId}${method === "POST" ? "/analysis" : ""}`, { method });
      if (method === "DELETE") onDeleted();
      else {
        rememberAnalysisJob(projectId, response.analysis_job_id);
        await onRefresh(response);
      }
    } catch (failure) {
      setError(failure.message || "操作失敗，請重試");
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };
  return <section role="alert" className="space-y-3 rounded-xl border border-destructive/30 bg-destructive/5 p-4">
    <p className="text-sm font-semibold text-destructive">{unavailable ? "無法取得分析狀態" : job.status === "failed" ? "分析失敗" : "分析已取消"}</p>
    <p className="break-all text-xs leading-5">{unavailable ? "未取得這筆分析的 Job ID，無法讀取本次錯誤原因。請確認校正完成後重新分析。" : job.error_summary || "工作未完成，請確認輸入後重跑。"}</p>
    {job?.finished_at && <p className="text-xs text-muted-foreground">結束時間：{new Date(job.finished_at).toLocaleString("zh-TW")}</p>}
    <p className="text-xs text-muted-foreground">請先排除錯誤再重跑；若校正底圖缺失，請先到校正設定重新產生底圖。</p>
    {error && <p className="text-sm text-destructive">{error}</p>}
    <div className="flex flex-wrap gap-2">
      <Button size="sm" disabled={busy || !canRetry || !projectId} onClick={() => runAction("POST")}>{busy ? "處理中…" : "重新分析"}</Button>
      <Button size="sm" variant="outline" disabled={busy || !projectId} onClick={() => navigate(`/sites/${site.id}/projects/${projectId}/calibration`)}>校正設定</Button>
      {showDelete && <Button size="sm" variant="destructive" disabled={busy || !canDelete || !projectId} onClick={() => setConfirmDelete(true)}>刪除專案</Button>}
    </div>
    {confirmDelete && <div role="alertdialog" aria-modal="true" aria-label="確認刪除專案" className="fixed inset-0 z-[120] flex items-center justify-center bg-black/50 p-4">
      <div className="max-w-md space-y-4 rounded-xl bg-card p-6 text-foreground shadow-xl">
        <h3 className="font-bold">刪除 {result.project?.filename || "這個專案"}？</h3>
        <p className="text-sm">專案將從清單移除，既有結果與檔案仍保留供稽核與復原。</p>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2"><Button variant="outline" disabled={busy} onClick={() => setConfirmDelete(false)}>取消</Button><Button variant="destructive" disabled={busy} onClick={() => runAction("DELETE")}>確認刪除</Button></div>
      </div>
    </div>}
  </section>;
}

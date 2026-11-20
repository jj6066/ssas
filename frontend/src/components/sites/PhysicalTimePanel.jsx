import React, { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { timeStatusLabel, zonedInputToIso } from "@/lib/physicalTime";

export default function PhysicalTimePanel({ videoId, time, error = null, analysis = null, canWrite, onSaved }) {
  const [open, setOpen] = useState(false);
  if (!time) return null;
  const validationRequired = time.reason?.code === "video_validation_required";
  return <section className="space-y-2 border-t border-border bg-muted/20 p-3 text-sm" aria-label="物理時間狀態">
    <p className="font-semibold">{timeStatusLabel(time)}{time.status === "time_confirmed" && time.source && `（${time.source === "ocr" ? "影片辨識" : "人工輸入"}）`}</p>
    {time.status === "recognizing_time" && <p className="text-xs text-muted-foreground">正在讀取影片中的時鐘，辨識完成前不需輸入。</p>}
    {time.status === "failed" && <p role="alert" className="text-xs text-destructive">{error?.message || time.reason?.message || "處理失敗，請聯絡管理員檢查。"}</p>}
    {time.status === "time_recognition_failed" && <p role="alert" className="text-xs text-destructive">{time.reason?.message || "OCR 未取得可靠時間，此影片僅允許 OCR。"}</p>}
    {time.status === "input_required" && <>
      <p className="text-xs text-muted-foreground">{validationRequired ? "此影片尚未完成驗證，請重新上傳後再確認物理時間。" : time.reason?.message || "無法取得可靠時鐘，請輸入參考影格的實際時間。"}</p>
      {!validationRequired && time.acquisition_mode !== "ocr_only" && <Button size="sm" variant="outline" disabled={!canWrite || !videoId} onClick={() => setOpen(true)}>輸入時間</Button>}
      {!canWrite && !validationRequired && <p className="text-xs text-muted-foreground">需 owner、admin 或 analyst 輸入。</p>}
    </>}
    {time.status === "time_confirmed" && analysis?.status === "waiting" && <p className="text-xs text-muted-foreground">{analysis.missing_requirements?.includes("calibration") ? "等待校正完成" : "等待後臺接續處理"}</p>}
    <PhysicalTimeDialog open={open} onOpenChange={setOpen} videoId={videoId} onSaved={onSaved} />
  </section>;
}

function PhysicalTimeDialog({ open, onOpenChange, videoId, onSaved }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [fields, setFields] = useState({});
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [review, setReview] = useState(false);
  const [images, setImages] = useState({ start: "pending", end: "pending" });
  const submitting = useRef(false);
  useEffect(() => { setStart(""); setEnd(""); setData(null); }, [videoId]);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true); setError(""); setImages({ start: "pending", end: "pending" }); setReview(false);
    api.request(`/api/videos/${videoId}/physical-time`).then((value) => {
      if (active) setData(value);
    }).catch((err) => { if (active) { setData(null); setError(err.message); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [open, videoId]);
  const reload = async () => {
    setLoading(true); setImages({ start: "pending", end: "pending" });
    try {
      const value = await api.request(`/api/videos/${videoId}/physical-time`);
      setData(value);
      return value;
    } finally { setLoading(false); }
  };
  const submit = async (event) => {
    event.preventDefault();
    if (submitting.current || !data?.reference || review) return;
    submitting.current = true; setSaving(true); setError(""); setFields({});
    try {
      const body = {
        reference_id: data.reference.reference_id,
        actual_start_at: zonedInputToIso(start, data.reference.timezone),
        actual_end_at: zonedInputToIso(end, data.reference.timezone),
      };
      if (Date.parse(body.actual_end_at) <= Date.parse(body.actual_start_at)) throw new Error("實際結束時間必須晚於開始時間。");
      const result = await api.request(`/api/videos/${videoId}/physical-time`, { method: "PUT", body: JSON.stringify(body) });
      setData(result); onSaved(result); onOpenChange(false);
    } catch (err) {
      const detail = err.data?.detail;
      setError(err.message); setFields(detail?.fields || {});
      if (["reference_changed", "physical_time_not_ready", "physical_time_already_confirmed", "video_validation_required"].includes(detail?.code)) {
        setReview(true);
        try {
          const current = await reload();
          if (current.physical_time.status === "time_confirmed") onSaved(current);
        } catch (refreshError) { setError(`${err.message}；重新讀取失敗：${refreshError.message}`); }
      }
    } finally { submitting.current = false; setSaving(false); }
  };
  const reference = data?.reference;
  const eligible = data?.physical_time?.status === "input_required" && data.physical_time.acquisition_mode !== "ocr_only" && reference;
  const ready = images.start === "loaded" && images.end === "loaded";
  return <Dialog open={open} onOpenChange={(value) => { if (!submitting.current) onOpenChange(value); }}>
    <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
      <DialogHeader className=""><DialogTitle>輸入物理時間</DialogTitle><DialogDescription>請核對首尾影格，輸入各影格對應的實際拍攝日期時間。</DialogDescription></DialogHeader>
      {loading && <p role="status" className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" />讀取參考影格中</p>}
      {error && <p role="alert" className="rounded border border-destructive/30 p-3 text-sm text-destructive">{error}</p>}
      {!loading && !data && <Button variant="outline" onClick={() => { void reload().catch((err) => setError(err.message)); }}>重新讀取</Button>}
      {data && !eligible && <div className="space-y-2 text-sm"><p>{timeStatusLabel(data.physical_time)}</p><p>{data.physical_time?.reason?.message || (!reference ? "尚無可提交的已驗證參考影格。" : "目前不需要人工輸入。")}</p>{data.physical_time?.status === "time_confirmed" && <p>後臺已保存：{data.physical_time.actual_start_at} ～ {data.physical_time.actual_end_at}</p>}</div>}
      {eligible && <form onSubmit={submit} className="space-y-4">
        <p className="text-sm">時區：<strong>{reference.timezone}</strong>（依地點設定）</p>
        <div className="grid gap-5 sm:grid-cols-2">{["start", "end"].map((key) => <div key={key} className="space-y-2">
          <p className="text-sm font-semibold">{key === "start" ? "首" : "尾"}影格 · 第 {reference[key].frame_number} 幀</p>
          <img key={`${reference.reference_id}-${key}-${loading}`} src={reference[key].image_url} alt={`${key === "start" ? "首" : "尾"}參考影格`} className="h-56 w-full rounded border bg-muted object-contain" onLoad={() => setImages((old) => ({ ...old, [key]: "loaded" }))} onError={() => setImages((old) => ({ ...old, [key]: "error" }))} />
          <label className="block text-sm">{key === "start" ? "實際開始時間" : "實際結束時間"}<input required type="datetime-local" step="0.001" value={key === "start" ? start : end} disabled={saving} onChange={(event) => (key === "start" ? setStart : setEnd)(event.target.value)} className="mt-1 w-full rounded-md border border-input bg-background p-2" /></label>
          {fields[`actual_${key}_at`] && <p className="text-xs text-destructive">{fields[`actual_${key}_at`] === "must_be_after_start" ? "結束時間必須晚於開始時間" : String(fields[`actual_${key}_at`])}</p>}
        </div>)}</div>
        {Object.values(images).includes("error") && <div role="alert" className="text-sm text-destructive">參考影格載入失敗，請重新讀取並核對。<Button type="button" variant="outline" disabled={saving || loading} onClick={() => { setReview(true); void reload().catch((err) => setError(err.message)); }}>重新讀取參考</Button></div>}
        {review && <Button type="button" variant="outline" disabled={loading || !ready} onClick={() => setReview(false)}>已重新核對影格與輸入時間</Button>}
        <div className="flex justify-end gap-2"><Button type="button" variant="outline" disabled={saving} onClick={() => onOpenChange(false)}>關閉</Button><Button type="submit" disabled={saving || loading || review || !ready}>{saving ? "儲存中…" : "儲存物理時間並繼續"}</Button></div>
      </form>}
    </DialogContent>
  </Dialog>;
}

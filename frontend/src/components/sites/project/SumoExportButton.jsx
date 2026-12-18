import React, { useRef, useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { api } from "@/api/client";
import { reportDisabledAccount } from "@/lib/accountDisabled";
import { Button } from "@/components/ui/button";

export default function SumoExportButton({ runId, label = "導出 SUMO", compact = true }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const downloading = useRef(false);
  const download = async () => {
    if (!runId || downloading.current) return;
    downloading.current = true;
    setBusy(true);
    setMessage("");
    try {
      const artifacts = await api.request(`/api/runs/${runId}/artifacts`);
      const bundle = artifacts
        .filter((item) => item.run_id === runId && item.artifact_type === "sumo_export_bundle" && item.content_url)
        .sort((a, b) => Number(b.version || 0) - Number(a.version || 0)
          || String(b.created_at || "").localeCompare(String(a.created_at || "")))[0];
      if (!bundle) {
        setMessage("此筆分析尚無 SUMO 匯出包。");
        return;
      }
      const response = await fetch(bundle.content_url, { credentials: "same-origin" });
      if (!response.ok) {
        const detail = await response.json().catch(() => null);
        reportDisabledAccount(response.status, detail);
        throw new Error(typeof detail?.detail === "string" ? detail.detail : detail?.detail?.message || `下載失敗（${response.status}）`);
      }
      const disposition = response.headers.get("Content-Disposition") || "";
      const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      let filename = disposition.match(/filename="([^"]+)"/i)?.[1] || bundle.filename || "sumo-export.zip";
      if (encodedName) {
        try { filename = decodeURIComponent(encodedName); } catch { /* Use the artifact filename. */ }
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = filename.replace(/[\\/]/g, "_");
      document.body.appendChild(link);
      link.click();
      link.remove();
      // Give the browser time to accept the download before releasing its blob.
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setMessage(error.message || "無法下載 SUMO 匯出包");
    } finally {
      downloading.current = false;
      setBusy(false);
    }
  };
  return <div className="min-w-0">
    <Button type="button" size="sm" variant="outline" className={`h-8 w-full min-w-0 px-2 ${compact ? "text-[10px]" : "text-sm"}`} disabled={!runId || busy} title={runId ? "下載這筆分析的 SUMO 匯出包" : "尚無可下載的分析 Run"} onClick={download}>
      {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />} {busy ? "下載中…" : label}
    </Button>
    {message && <p role="status" className="mt-2 break-words text-xs text-destructive">{message}</p>}
  </div>;
}

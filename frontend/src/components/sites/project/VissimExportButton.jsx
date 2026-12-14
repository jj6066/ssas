import React, { useRef, useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { api } from "@/api/client";
import { reportDisabledAccount } from "@/lib/accountDisabled";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

export default function VissimExportButton({ runId }) {
  const [expanded, setExpanded] = useState(false);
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
      const requested = [
        { kind: "vissim_simulation_bundle", label: "模擬輸入包" },
        { kind: "vissim_replay_bundle", label: "重播輸入包" },
      ];
      const bundles = requested.map(({ kind, label }) => {
        const bundle = artifacts
          .filter((item) => item.run_id === runId && item.artifact_type === kind && item.content_url)
          .sort((a, b) => Number(b.version || 0) - Number(a.version || 0)
            || String(b.created_at || "").localeCompare(String(a.created_at || "")))[0];
        if (!bundle) throw new Error(`此筆分析尚無 VISSIM ${label}，無法下載完整兩包。`);
        return { ...bundle, kind, label };
      });
      const results = await Promise.allSettled(bundles.map(async (bundle) => {
      const response = await fetch(bundle.content_url, { credentials: "same-origin" });
      if (!response.ok) {
        const detail = await response.json().catch(() => null);
        reportDisabledAccount(response.status, detail);
        throw new Error(typeof detail?.detail === "string" ? detail.detail : detail?.detail?.message || `下載失敗（${response.status}）`);
      }
      const disposition = response.headers.get("Content-Disposition") || "";
      const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      let filename = disposition.match(/filename="([^"]+)"/i)?.[1] || bundle.filename || `${bundle.kind}.zip`;
      if (encodedName) {
        try { filename = decodeURIComponent(encodedName); } catch { /* Use the artifact filename. */ }
      }
      return { blob: await response.blob(), filename };
      }));
      const failures = results.flatMap((result, index) => result.status === "rejected"
        ? [`${bundles[index].label}：${result.reason?.message || "下載失敗"}`] : []);
      if (failures.length) throw new Error(failures.join("；"));
      for (const result of results) {
        const { blob, filename } = result.value;
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename.replace(/[\\/]/g, "_");
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      setExpanded(false);
      setMessage("已送出兩個檔案的下載；若瀏覽器詢問，請允許下載多個檔案。");
    } catch (error) {
      setMessage(error.message || "無法下載 VISSIM 輸入包");
    } finally {
      downloading.current = false;
      setBusy(false);
    }
  };
  return <div className="min-w-0">
    <Button type="button" size="sm" variant="outline" className="h-8 w-full min-w-0 px-2 text-[10px]" disabled={!runId || busy} aria-haspopup="dialog" title={runId ? "下載 VISSIM 模擬與重播輸入包" : "尚無可下載的分析 Run"} onClick={() => setExpanded((value) => !value)}>
      {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />} {busy ? "下載中…" : "導出 VISSIM"}
    </Button>
    <Dialog open={expanded} onOpenChange={(open) => { if (!busy) { setExpanded(open); setMessage(""); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>導出 VISSIM</DialogTitle>
          <DialogDescription>支援 VISSIM 2020～2024。確認後將一併下載「模擬輸入包」與「重播輸入包」兩個檔案。</DialogDescription>
        </DialogHeader>
        <p className="text-sm text-muted-foreground">若瀏覽器詢問，請允許此網站下載多個檔案。</p>
        {message && <p role="alert" className="text-sm text-destructive">{message}</p>}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={() => setExpanded(false)}>取消</Button>
          <Button type="button" disabled={busy} onClick={download}>{busy ? "下載中…" : "下載兩個輸入包"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
    {message && <p role="status" className="mt-2 break-words text-xs text-destructive">{message}</p>}
  </div>;
}

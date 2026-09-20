import React, { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { exportElementAsPng } from "@/lib/pngExport";

export default function PngExportButton({ targetRef = null, onExport = null, filename = "ai-ssas-export", label = "匯出圖表 PNG", dark = false, className = "" }) {
  const [state, setState] = useState("idle");

  const exportPng = async () => {
    if (state === "working") return;
    setState("working");
    try {
      if (onExport) await onExport();
      else await exportElementAsPng(targetRef?.current, filename);
      setState("done");
      window.setTimeout(() => setState("idle"), 1200);
    } catch (error) {
      console.error("PNG export failed", error);
      setState("error");
      window.setTimeout(() => setState("idle"), 2500);
    }
  };

  const accessibleLabel = state === "working" ? "正在匯出 PNG" : state === "error" ? "PNG 匯出失敗，請重試" : label;
  return <button
    type="button"
    onClick={exportPng}
    disabled={state === "working"}
    data-export-ignore="true"
    aria-label={accessibleLabel}
    title={accessibleLabel}
    className={cn(
      "inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors disabled:opacity-50",
      dark ? "border-white/15 bg-slate-950/85 text-white hover:bg-white/15" : "border-border bg-background text-muted-foreground hover:bg-muted hover:text-foreground",
      className
    )}
  >
    {state === "working" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
  </button>;
}

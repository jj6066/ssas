import React, { useEffect, useState } from "react";
import { Download, Loader2, MapPin, X } from "lucide-react";
import { geographicMapError, getGeographicMap, svgFilename, validateGeographicSvg } from "@/api/geographicMap";
import * as Dialog from "@radix-ui/react-dialog";

const actionClass = "inline-flex items-center justify-center rounded-md border px-4 py-2 text-sm font-medium hover:bg-muted";

export default function SiteGeographicMap({ site, open, onOpenChange }) {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState({ loading: false, error: "", result: null, url: "" });

  useEffect(() => {
    if (!open || !site.id) {
      setState({ loading: false, error: "", result: null, url: "" });
      return;
    }
    const controller = new AbortController();
    let url = "";
    setState({ loading: true, error: "", result: null, url: "" });
    getGeographicMap(site.id, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      validateGeographicSvg(result.svg);
      url = URL.createObjectURL(new Blob([result.svg], { type: "image/svg+xml" }));
      setState({ loading: false, error: "", result, url });
    }).catch((error) => {
      if (!controller.signal.aborted) setState({ loading: false, error: geographicMapError(error), result: null, url: "" });
    });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [open, site.id, retry]);

  return <Dialog.Root open={open} onOpenChange={onOpenChange}>
    <Dialog.Portal><Dialog.Overlay className="fixed inset-0 z-50 bg-black/60" /><Dialog.Content aria-describedby={undefined} className="fixed left-1/2 top-1/2 z-50 flex max-h-[94vh] w-[96vw] max-w-[86.4rem] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-lg border bg-background p-6 shadow-lg">
      <Dialog.Title className="pr-8 text-lg font-semibold">{state.result?.site_name || site.name || "地理位置"}</Dialog.Title>
      {state.loading ? <div role="status" className="flex h-64 items-center justify-center gap-2 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin" />載入地理位置圖…</div>
        : state.error ? <div role="alert" className="flex min-h-64 flex-col items-center justify-center gap-4 text-center"><MapPin className="h-8 w-8 text-muted-foreground" /><p>{state.error}</p><button type="button" className={actionClass} onClick={() => setRetry((value) => value + 1)}>重新載入</button></div>
          : state.result ? <>
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span>正北朝上 · N 0°</span>
              <a className={actionClass} href={state.url} download={svgFilename(state.result.site_name)}><Download className="mr-2 h-4 w-4" />下載 SVG</a>
            </div>
            <div className="overflow-auto rounded-lg border bg-white"><img src={state.url} alt={`${state.result.site_name} 周邊地理位置及觀測範圍，正北朝上`} className="h-[72vh] min-h-64 w-full object-contain" onError={() => setState((current) => ({ ...current, error: "SVG 圖片無法顯示，請聯絡後臺確認。" }))} /></div>
          </> : <div className="flex h-64 items-center justify-center text-muted-foreground">尚無地理位置圖。</div>}
    <Dialog.Close className="absolute right-4 top-4 rounded p-1 hover:bg-muted" aria-label="關閉地理位置"><X className="h-4 w-4" /></Dialog.Close></Dialog.Content></Dialog.Portal>
  </Dialog.Root>;
}

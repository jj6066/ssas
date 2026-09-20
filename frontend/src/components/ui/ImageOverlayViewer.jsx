import React, { useEffect, useRef, useState } from "react";
import { Maximize2, Minimize2, RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import PngExportButton from "@/components/ui/PngExportButton";
import { cn } from "@/lib/utils";

export default function ImageOverlayViewer({
  backgroundUrl,
  viewBox,
  children,
  ariaLabel = "影像檢視器",
  filename = "ai-ssas-image",
  onExport,
  className,
}) {
  const viewerRef = useRef(null);
  const dragRef = useRef(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [fullscreen, setFullscreen] = useState(false);
  const width = Math.max(Number(viewBox?.width) || 1, 1);
  const height = Math.max(Number(viewBox?.height) || 1, 1);
  const minX = Number(viewBox?.minX) || 0;
  const minY = Number(viewBox?.minY) || 0;

  const reset = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };
  const adjustZoom = (factor) => setZoom((value) => Math.max(0.5, Math.min(8, value * factor)));
  const fitWidth = () => {
    const bounds = viewerRef.current?.getBoundingClientRect();
    if (!bounds?.width || !bounds?.height) return;
    const displayedWidth = Math.min(bounds.width, bounds.height * (width / height));
    setZoom(Math.max(1, Math.min(8, bounds.width / Math.max(displayedWidth, 1))));
    setPan({ x: 0, y: 0 });
  };

  useEffect(() => {
    const handleFullscreen = () => setFullscreen(document.fullscreenElement === viewerRef.current);
    document.addEventListener("fullscreenchange", handleFullscreen);
    return () => document.removeEventListener("fullscreenchange", handleFullscreen);
  }, []);

  return (
    <div
      ref={viewerRef}
      className={cn(
        "relative min-h-0 overflow-hidden bg-slate-950 touch-none",
        fullscreen ? "h-screen rounded-none" : "h-full rounded-lg",
        className,
      )}
      onWheel={(event) => {
        event.preventDefault();
        adjustZoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
      }}
      onDoubleClick={() => fullscreen ? document.exitFullscreen?.() : viewerRef.current?.requestFullscreen?.()}
      onPointerDown={(event) => {
        if (event.button !== 0 || event.target.closest("button,[data-overlay-interactive='true']")) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        dragRef.current = { x: event.clientX, y: event.clientY, pan };
      }}
      onPointerMove={(event) => {
        if (!dragRef.current) return;
        setPan({
          x: dragRef.current.pan.x + event.clientX - dragRef.current.x,
          y: dragRef.current.pan.y + event.clientY - dragRef.current.y,
        });
      }}
      onPointerUp={() => { dragRef.current = null; }}
      onPointerCancel={() => { dragRef.current = null; }}
    >
      <div className="absolute inset-0 origin-center" style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}>
        {backgroundUrl && <img src={backgroundUrl} alt="場址鳥瞰底圖" className="pointer-events-none absolute inset-0 h-full w-full select-none object-contain" />}
        <svg
          viewBox={`${minX} ${minY} ${width} ${height}`}
          preserveAspectRatio="xMidYMid meet"
          className="absolute inset-0 h-full w-full"
          aria-label={ariaLabel}
        >
          {children}
        </svg>
      </div>
      <div className="absolute bottom-2 right-2 z-20 flex items-center gap-1 rounded-lg border border-white/15 bg-slate-950/85 p-1 text-white shadow-lg backdrop-blur" data-export-ignore="true">
        <ViewerControl label="符合寬度" onClick={fitWidth}><span className="text-xs font-bold">↔</span></ViewerControl>
        <ViewerControl label="完整顯示" onClick={reset}><span className="text-xs font-bold">⊡</span></ViewerControl>
        <ViewerControl label="縮小" onClick={() => adjustZoom(1 / 1.2)}><ZoomOut className="h-3.5 w-3.5" /></ViewerControl>
        <button type="button" onClick={reset} className="min-w-12 rounded px-1.5 py-1 text-[10px] font-semibold hover:bg-white/15" aria-label="重設影像縮放" title="重設縮放">{Math.round(zoom * 100)}%</button>
        <ViewerControl label="放大" onClick={() => adjustZoom(1.2)}><ZoomIn className="h-3.5 w-3.5" /></ViewerControl>
        <ViewerControl label="重設位置" onClick={reset}><RotateCcw className="h-3.5 w-3.5" /></ViewerControl>
        <ViewerControl label={fullscreen ? "離開全螢幕" : "全螢幕"} onClick={() => fullscreen ? document.exitFullscreen?.() : viewerRef.current?.requestFullscreen?.()}>{fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}</ViewerControl>
        {onExport && <PngExportButton dark className="h-auto w-auto border-transparent bg-transparent p-1.5" filename={filename} label="匯出影像 PNG" onExport={onExport} />}
      </div>
    </div>
  );
}

function ViewerControl({ label, onClick, children }) {
  return <button type="button" onClick={onClick} aria-label={label} title={label} className="rounded p-1.5 hover:bg-white/15">{children}</button>;
}

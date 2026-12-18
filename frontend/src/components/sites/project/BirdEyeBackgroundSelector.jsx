import React from "react";

export default function BirdEyeBackgroundSelector({ project, children = null, compact = false }) {
  if (!project.onBirdEyeStyleChange) return null;
  const backgrounds = project.birdEyeBackgrounds;
  return <div className={compact ? "flex max-w-full flex-wrap items-center gap-3 px-2 text-sm" : "mb-3 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card px-3 py-2 text-sm"}>
    <label className="flex items-center gap-2 whitespace-nowrap font-medium">
      鳥瞰底圖
      <select aria-label="鳥瞰底圖" value={project.birdEyeStyle} onChange={(event) => project.onBirdEyeStyleChange(event.target.value)} className="h-9 rounded-md border border-input bg-background px-2 text-sm">
        <option value="aerial">模擬空拍圖</option>
        <option value="sumo" disabled={!backgrounds?.sumo?.imageUrl}>SUMO style 路網圖{!backgrounds?.sumo?.imageUrl ? "（尚未產生）" : ""}</option>
      </select>
    </label>
    {children}
    {project.artifactCatalog?.status === "error"
      ? <span role="status" className="text-xs text-destructive">無法載入底圖清單，請重新整理。</span>
      : !backgrounds?.sumo?.imageUrl && <span className="text-xs text-muted-foreground">此筆分析尚無 SUMO 路網圖。</span>}
  </div>;
}

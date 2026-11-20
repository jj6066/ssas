import React, { useEffect, useMemo, useRef, useState } from "react";
import Hls from "hls.js";
import {
  ChevronLeft,
  ChevronRight,
  FastForward,
  Gauge,
  Maximize2,
  Minimize2,
  Pause,
  Play,
  Rewind,
  Square,
} from "lucide-react";
import { cn } from "@/lib/utils";

const PLAYBACK_RATES = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2];

const formatTime = (seconds, frameRate) => {
  const safe = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const secs = Math.floor(safe % 60);
  const frames = Math.floor((safe % 1) * frameRate);
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}.${String(frames).padStart(2, "0")}`;
};

function useHls(videoRef, url, onError) {
  useEffect(() => {
    const video = videoRef.current;
    const candidates = (Array.isArray(url) ? url : [url]).filter(Boolean);
    if (!video || !candidates.length) {
      onError("");
      return undefined;
    }
    let hls;
    let nativeErrorHandler;
    let disposed = false;
    let generation = 0;

    const clearSource = () => {
      hls?.destroy();
      hls = undefined;
      if (nativeErrorHandler) video.removeEventListener("error", nativeErrorHandler);
      nativeErrorHandler = undefined;
      video.removeAttribute("src");
    };

    const loadCandidate = (index) => {
      if (disposed) return;
      clearSource();
      onError("");
      const candidate = candidates[index];
      const currentGeneration = ++generation;
      const tryNext = () => {
        if (disposed || currentGeneration !== generation) return;
        if (index + 1 < candidates.length) loadCandidate(index + 1);
        else onError("影片無法載入");
      };
      const isHls = candidate.split("?", 1)[0].toLowerCase().endsWith(".m3u8");

      if (!isHls) {
        tryNext();
        return;
      }
      if (video.canPlayType("application/vnd.apple.mpegurl")) {
        nativeErrorHandler = tryNext;
        video.addEventListener("error", nativeErrorHandler, { once: true });
        video.src = candidate;
        video.load();
        return;
      }
      if (!Hls.isSupported()) {
        tryNext();
        return;
      }
      hls = new Hls({ enableWorker: true, backBufferLength: 30 });
      hls.loadSource(candidate);
      hls.attachMedia(video);
      hls.on(Hls.Events.ERROR, (_event, data) => {
        if (!data.fatal) return;
        if (data.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
        else tryNext();
      });
    };

    loadCandidate(0);
    return () => {
      disposed = true;
      clearSource();
      video.load();
    };
  }, [onError, url, videoRef]);
}

export default function SynchronizedHlsPlayer({ leftUrl, rightUrl, leftTitle = "車輛 ID 影片", rightTitle = "同步影片", rightStream = "secondary", rightEmptyMessage = "", compact = false, observationRegion = null, highlight = null, highlights = null, sourceWidth = 1920, sourceHeight = 1080, frameRate = 30, events = [], selectedId, onSelectEvent = () => {}, seekToSeconds = null, onTimeChange = () => {}, onExpandedChange = () => {} }) {
  const playerRef = useRef(null);
  const leftVideoRef = useRef(null);
  const rightVideoRef = useRef(null);
  const leftPaneRef = useRef(null);
  const rightPaneRef = useRef(null);
  const syncingRef = useRef(false);
  const lastSelectedIdRef = useRef(selectedId);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [rate, setRate] = useState(1);
  const [errors, setErrors] = useState({ left: "", right: "" });
  const [expandedPane, setExpandedPane] = useState(null);
  const [fullscreenPane, setFullscreenPane] = useState(null);
  const visibleHighlights = Array.isArray(highlights) ? highlights : highlight ? [highlight] : [];
  const effectiveFrameRate = Number.isFinite(Number(frameRate)) && Number(frameRate) > 0 ? Number(frameRate) : 30;
  const hasRightUrl = Array.isArray(rightUrl) ? rightUrl.length > 0 : Boolean(rightUrl);
  const hasRightPane = hasRightUrl || Boolean(rightEmptyMessage);

  const setLeftError = useMemo(() => (message) => setErrors((value) => ({ ...value, left: message })), []);
  const setRightError = useMemo(() => (message) => setErrors((value) => ({ ...value, right: message })), []);
  useHls(leftVideoRef, leftUrl, setLeftError);
  useHls(rightVideoRef, rightUrl, setRightError);

  const videos = () => [leftVideoRef.current, hasRightUrl ? rightVideoRef.current : null].filter(Boolean);

  const synchronizeTo = (time) => {
    syncingRef.current = true;
    videos().forEach((video) => { video.currentTime = time; });
    setCurrentTime(time);
    window.setTimeout(() => { syncingRef.current = false; }, 80);
  };

  const play = async () => {
    const available = videos();
    if (!available.length) return;
    const masterTime = leftVideoRef.current?.currentTime || currentTime;
    available.forEach((video) => {
      video.currentTime = masterTime;
      video.playbackRate = rate;
    });
    await Promise.allSettled(available.map((video) => video.play()));
    setPlaying(true);
  };

  const pause = () => {
    videos().forEach((video) => video.pause());
    setPlaying(false);
  };

  const stop = () => {
    pause();
    synchronizeTo(0);
  };

  const seekBy = (seconds) => {
    pause();
    synchronizeTo(Math.max(0, Math.min(duration || Infinity, currentTime + seconds)));
  };

  const changeRate = (direction) => {
    const index = PLAYBACK_RATES.indexOf(rate);
    const next = PLAYBACK_RATES[Math.max(0, Math.min(PLAYBACK_RATES.length - 1, index + direction))];
    setRate(next);
    videos().forEach((video) => { video.playbackRate = next; });
  };

  const toggleFullscreen = async (pane) => {
    const player = playerRef.current;
    if (!player) return;
    if (fullscreenPane) {
      if (document.fullscreenElement) await document.exitFullscreen?.();
      setFullscreenPane(null);
      return;
    }
    setFullscreenPane(pane);
    try {
      await player.requestFullscreen?.();
    } catch {
      setFullscreenPane(null);
    }
  };

  useEffect(() => {
    const handleFullscreenChange = () => {
      if (document.fullscreenElement !== playerRef.current) setFullscreenPane(null);
    };
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", handleFullscreenChange);
  }, []);

  useEffect(() => {
    if (!fullscreenPane && !expandedPane) return undefined;
    const handleEscape = (event) => {
      if (event.key !== "Escape") return;
      if (fullscreenPane) {
        if (document.fullscreenElement) document.exitFullscreen?.();
        setFullscreenPane(null);
        return;
      }
      setExpandedPane(null);
      onExpandedChange(false, null);
    };
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [expandedPane, fullscreenPane, onExpandedChange]);

  const selected = events.find((event) => event.id === selectedId);
  useEffect(() => {
    if (!selected || !duration || lastSelectedIdRef.current === selectedId) return;
    lastSelectedIdRef.current = selectedId;
    pause();
    synchronizeTo((selected.progress / 100) * duration);
    // Event selection is an intentional external seek.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [duration, selectedId]);

  useEffect(() => {
    const requestedTime = typeof seekToSeconds === "object" ? seekToSeconds?.time : seekToSeconds;
    if (!Number.isFinite(requestedTime)) return;
    pause();
    synchronizeTo(Math.max(0, Math.min(duration || Infinity, requestedTime)));
    // Vehicle selection is an intentional external seek.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seekToSeconds]);

  const handleTimeUpdate = () => {
    const left = leftVideoRef.current;
    const right = rightVideoRef.current;
    if (!left || syncingRef.current) return;
    setCurrentTime(left.currentTime);
    onTimeChange(left.currentTime);
    if (right?.readyState >= 1 && Math.abs(right.currentTime - left.currentTime) > 0.18) right.currentTime = left.currentTime;
  };

  const synchronizeRightSource = () => {
    const left = leftVideoRef.current;
    const right = rightVideoRef.current;
    if (!left || !right || right.readyState < 1) return;
    right.currentTime = left.currentTime;
    right.playbackRate = left.playbackRate;
    if (!left.paused && !left.ended) right.play().catch(() => setRightError("影片無法播放，請重新按播放"));
    else right.pause();
  };

  const handleDuration = () => {
    const value = leftVideoRef.current?.duration;
    if (Number.isFinite(value)) setDuration(value);
  };

  const toggleExpanded = (pane) => {
    setExpandedPane((current) => {
      const next = current === pane ? null : pane;
      onExpandedChange(Boolean(next), next);
      return next;
    });
  };

  const handlePlayerKeyDown = (event) => {
    const target = event.target;
    if (target instanceof HTMLElement && (target.closest("button, input, select, textarea, [contenteditable='true']"))) return;
    if (event.code === "Space") {
      event.preventDefault();
      if (playing) pause();
      else play();
      return;
    }
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const direction = event.key === "ArrowLeft" ? -1 : 1;
      seekBy(direction * (event.shiftKey ? 5 : 1 / effectiveFrameRate));
      return;
    }
    if (event.key.toLowerCase() === "f") {
      event.preventDefault();
      toggleFullscreen(expandedPane || "left");
    }
  };

  const compactControls = compact && !fullscreenPane;

  return (
    <section ref={playerRef} role="region" aria-label="同步影片播放器" tabIndex={0} onKeyDown={handlePlayerKeyDown} onPointerDown={(event) => { if (!event.target.closest("button, input, select, textarea")) event.currentTarget.focus({ preventScroll: true }); }} className={cn("relative overflow-hidden rounded-xl border border-border bg-card shadow-soft outline-none focus-visible:ring-2 focus-visible:ring-ring", compact && "flex h-full min-h-0 flex-col", fullscreenPane && "fixed inset-0 z-[100] flex h-screen w-screen flex-col rounded-none border-0 bg-black")}>
      <div className={cn("grid gap-px bg-border", (compact || fullscreenPane) && "min-h-0 flex-1", hasRightPane && !expandedPane && !fullscreenPane && "grid-rows-2 lg:grid-cols-2 lg:grid-rows-1")}>
        <StreamPane ref={leftPaneRef} title={leftTitle} stream="tracking" compact={compact} multiple={hasRightPane} expanded={expandedPane === "left"} fullscreen={fullscreenPane === "left"} hidden={expandedPane === "right" || fullscreenPane === "right"} onExpand={() => toggleExpanded("left")} onFullscreen={() => toggleFullscreen("left")} error={errors.left}>
          <video ref={leftVideoRef} playsInline preload="metadata" className="h-full w-full bg-black object-contain" onTimeUpdate={handleTimeUpdate} onDurationChange={handleDuration} onLoadedMetadata={handleDuration} onEnded={() => setPlaying(false)} />
          {observationRegion && <ObservationOverlay width={sourceWidth} height={sourceHeight} points={observationRegion.points} />}
          {visibleHighlights.length > 0 && <svg viewBox={`0 0 ${sourceWidth} ${sourceHeight}`} preserveAspectRatio="xMidYMid meet" className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden="true">
            {visibleHighlights.map((item, index) => {
              const color = item.color || (index === 0 ? "#22d3ee" : "#fbbf24");
              const labelX = Math.max(0, item.bbox_x1 - 14);
              const labelY = Math.max(0, item.bbox_y1 - 62);
              return <g key={`${item.label || "vehicle"}-${index}`}>
                <rect x={Math.max(0, item.bbox_x1 - 14)} y={Math.max(0, item.bbox_y1 - 14)} width={Math.max(36, item.bbox_x2 - item.bbox_x1 + 28)} height={Math.max(36, item.bbox_y2 - item.bbox_y1 + 28)} rx="8" fill={`${color}22`} stroke={color} strokeWidth="8" />
                <rect x={labelX} y={labelY} width="150" height="48" rx="8" fill={color} />
                <text x={Math.max(8, item.bbox_x1)} y={Math.max(34, item.bbox_y1 - 27)} fill="#111827" fontSize="30" fontWeight="800">{item.label}</text>
              </g>;
            })}
          </svg>}
        </StreamPane>
        {hasRightPane && <StreamPane ref={rightPaneRef} title={rightTitle} stream={rightStream} compact={compact} multiple expanded={expandedPane === "right"} fullscreen={fullscreenPane === "right"} hidden={expandedPane === "left" || fullscreenPane === "left"} onExpand={() => toggleExpanded("right")} onFullscreen={() => toggleFullscreen("right")} error={errors.right} emptyMessage={hasRightUrl ? "" : rightEmptyMessage}>
          {hasRightUrl && <video ref={rightVideoRef} onLoadedMetadata={synchronizeRightSource} playsInline muted preload="metadata" className={cn("h-full w-full object-contain", ["aerial", "sumo"].includes(rightStream) ? "bg-[#E8EEF3]" : "bg-black")} />}
        </StreamPane>}
      </div>

      <div className={cn("px-3", fullscreenPane ? "absolute inset-x-4 bottom-4 z-30 rounded-xl border border-white/15 bg-slate-950/90 py-3 text-white shadow-2xl backdrop-blur sm:px-4" : "border-t border-border", !fullscreenPane && (compact ? "py-2" : "py-3 sm:px-4"))}>
        <div className="flex items-center gap-3">
          <span className="w-[72px] font-mono text-[10px] text-muted-foreground sm:w-[84px] sm:text-[11px]">{formatTime(currentTime, effectiveFrameRate)}</span>
          <div className="relative flex-1">
            <input type="range" min="0" max={duration || 1} step={1 / effectiveFrameRate} value={Math.min(currentTime, duration || 1)} onChange={(event) => { pause(); synchronizeTo(Number(event.target.value)); }} className="h-2 w-full cursor-pointer accent-primary" aria-label="影片時間軸" />
            {duration > 0 && events.map((event) => <button key={event.id} type="button" onClick={() => onSelectEvent(event.id)} className={cn("absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white", event.id === selectedId ? "bg-red-500 ring-2 ring-red-200" : "bg-amber-400")} style={{ left: `${event.progress}%` }} title={`${event.id} ${event.time}`} />)}
          </div>
          <span className="w-[72px] text-right font-mono text-[10px] text-muted-foreground sm:w-[84px] sm:text-[11px]">{formatTime(duration, effectiveFrameRate)}</span>
        </div>

        <div className={cn("flex items-center", compactControls ? "flex-nowrap gap-1" : "flex-wrap gap-1.5", fullscreenPane ? "mt-3 justify-end" : "justify-center", !fullscreenPane && (compact ? "mt-2" : "mt-3"))}>
          <Control compact={compactControls} label="快退 5 秒" onClick={() => seekBy(-5)}><Rewind className="h-4 w-4" /><span className="text-[9px]">5s</span></Control>
          <Control compact={compactControls} label="上一幀" onClick={() => seekBy(-1 / effectiveFrameRate)}><ChevronLeft className="h-4 w-4" /><span className="text-[10px]">幀</span></Control>
          <Control compact={compactControls} label={playing ? "暫停" : "播放"} primary onClick={playing ? pause : play}>{playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}</Control>
          <Control compact={compactControls} label="停止" onClick={stop}><Square className="h-3.5 w-3.5" /></Control>
          <Control compact={compactControls} label="下一幀" onClick={() => seekBy(1 / effectiveFrameRate)}><span className="text-[10px]">幀</span><ChevronRight className="h-4 w-4" /></Control>
          <Control compact={compactControls} label="快轉 5 秒" onClick={() => seekBy(5)}><FastForward className="h-4 w-4" /><span className="text-[9px]">5s</span></Control>
          <span className={cn("h-6 w-px bg-border", compactControls ? "mx-0.5" : "mx-1")} />
          <Control compact={compactControls} label="降低播放速度" onClick={() => changeRate(-1)} disabled={rate === PLAYBACK_RATES[0]}><ChevronLeft className="h-3.5 w-3.5" /></Control>
          <span className={cn("inline-flex items-center justify-center gap-1 rounded-lg border border-border bg-secondary/55 font-mono text-xs font-semibold", compactControls ? "h-8 min-w-[52px] px-1" : "h-9 min-w-[68px] px-2")}><Gauge className="h-3.5 w-3.5 text-accent" /> {rate}×</span>
          <Control compact={compactControls} label="提高播放速度" onClick={() => changeRate(1)} disabled={rate === PLAYBACK_RATES.at(-1)}><ChevronRight className="h-3.5 w-3.5" /></Control>
        </div>
      </div>
    </section>
  );
}

const StreamPane = React.forwardRef(function StreamPane({ title, stream, compact, multiple, expanded, fullscreen, hidden, onExpand, onFullscreen, error, emptyMessage, children }, ref) {
  const restoreLabel = multiple ? "還原雙畫面" : "還原顯示";
  return (
    <div ref={ref} className={cn("ssas-stream-pane bg-slate-950", (compact || fullscreen) && "flex min-h-0 flex-col", hidden && "hidden")}>
      <div className="flex items-center justify-between border-b border-white/10 bg-slate-950 px-3 py-2 text-white">
        <div><span className="text-xs font-semibold">{title}</span><span className="ml-2 font-mono text-[9px] text-white/40">{stream}</span></div>
        <div className="flex items-center gap-1">
          {!fullscreen && <button type="button" onClick={onExpand} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[10px] font-semibold text-white/70 hover:bg-white/10 hover:text-white" aria-label={expanded ? `${title}${restoreLabel}` : `${title}放大顯示`}>
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            {expanded ? restoreLabel : "放大顯示"}
          </button>}
          <button type="button" onClick={onFullscreen} className="rounded-md p-1.5 text-white/65 hover:bg-white/10 hover:text-white" aria-label={`${title}${fullscreen ? "退出全螢幕" : "全螢幕"}`} title={fullscreen ? "退出全螢幕" : "瀏覽器全螢幕"}>{fullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}</button>
        </div>
      </div>
      <div className={cn("ssas-stream-video relative overflow-hidden", ["aerial", "sumo"].includes(stream) ? "bg-[#E8EEF3]" : "bg-black", fullscreen ? "min-h-0 flex-1" : expanded ? "h-[clamp(320px,calc(100dvh-22rem),620px)]" : compact ? "min-h-0 flex-1" : "h-[clamp(300px,48vh,520px)]")}>
        {children}
        {emptyMessage && !error && <div className="absolute inset-0 flex items-center justify-center bg-slate-950 px-6 text-center text-sm text-slate-300">{emptyMessage}</div>}
        {error && <div className="absolute inset-0 flex items-center justify-center bg-slate-950/85 px-6 text-center text-sm text-red-200">{error}</div>}
      </div>
    </div>
  );
});

function Control({ label, onClick, children, primary, disabled, compact = false }) {
  return <button type="button" onClick={onClick} disabled={disabled} aria-label={label} title={label} className={cn("inline-flex items-center justify-center gap-0.5 rounded-lg border transition-colors disabled:cursor-not-allowed disabled:opacity-35", compact ? "h-8 min-w-8 px-1.5" : "h-9 min-w-9 px-2", primary ? "border-primary bg-primary text-primary-foreground hover:bg-primary/90" : "border-border bg-card text-foreground hover:bg-muted")}>{children}</button>;
}

function ObservationOverlay({ width, height, points }) {
  if (!(width > 0 && height > 0)) return null;
  return <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" className="pointer-events-none absolute inset-0 h-full w-full" role="img" aria-label="觀察區域">
    <polygon points={points.map(({ x, y }) => `${x},${y}`).join(" ")} fill="#38bdf8" fillOpacity="0.15" stroke="#38bdf8" strokeOpacity="0.85" strokeWidth="2" vectorEffect="non-scaling-stroke" />
  </svg>;
}

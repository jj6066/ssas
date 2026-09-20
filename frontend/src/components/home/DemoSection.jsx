import React, { useState, useEffect } from "react";
import { Play, Pause, Volume2, VolumeX, Maximize, VideoOff } from "lucide-react";
import { t } from "@/lib/i18n";
import { api } from "@/api/client";

const PLACEHOLDERS = [
  { conflict_type: "crossing", titleKey: "home.demo.crossing", titleEnKey: "home.demo.crossingEn" },
  { conflict_type: "rear_end", titleKey: "home.demo.rearEnd", titleEnKey: "home.demo.rearEndEn" },
  { conflict_type: "lane_change", titleKey: "home.demo.laneChange", titleEnKey: "home.demo.laneChangeEn" },
];

function DemoCard({ item }) {
  const videoRef = React.useRef(null);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(true);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) { v.play(); setPlaying(true); } else { v.pause(); setPlaying(false); }
  };
  const toggleMute = () => {
    const v = videoRef.current;
    if (!v) return;
    v.muted = !v.muted; setMuted(v.muted);
  };
  const fullscreen = () => {
    const v = videoRef.current;
    if (v?.requestFullscreen) v.requestFullscreen();
  };

  const hasVideo = !!item?.video_url;
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card shadow-soft">
      <div className="relative aspect-video bg-muted">
        {hasVideo ? (
          <video
            ref={videoRef}
            src={item.video_url}
            poster={item.thumbnail_url}
            loop
            muted={muted}
            playsInline
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-muted-foreground">
            <VideoOff className="h-8 w-8" />
            <p className="text-sm font-medium">{t("home.demo.preparing")}</p>
            <p className="text-xs text-muted-foreground/70">{t("home.demo.preparingDesc")}</p>
          </div>
        )}
        {hasVideo && (
          <div className="absolute bottom-2 left-2 right-2 flex items-center gap-1.5 rounded-md bg-background/80 backdrop-blur px-2 py-1.5">
            <button onClick={togglePlay} className="rounded p-1 hover:bg-muted" aria-label="play">
              {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            </button>
            <button onClick={toggleMute} className="rounded p-1 hover:bg-muted" aria-label="mute">
              {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
            </button>
            <button onClick={fullscreen} className="ml-auto rounded p-1 hover:bg-muted" aria-label="fullscreen">
              <Maximize className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>
      <div className="p-4">
        <h3 className="font-display text-base font-semibold">{item._title}</h3>
        <p className="text-xs text-muted-foreground">{item._titleEn}</p>
        {item.description && <p className="mt-2 text-sm text-muted-foreground leading-relaxed">{item.description}</p>}
      </div>
    </div>
  );
}

export default function DemoSection() {
  const [videos, setVideos] = useState([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    api.entities.DemoVideo.list("order", 50)
      .then((list) => {
        const published = (list || []).filter((v) => v.is_published);
        setVideos(published);
      })
      .catch(() => setVideos([]))
      .finally(() => setLoaded(true));
  }, []);

  const cards = PLACEHOLDERS.map((p) => {
    const match = videos.find((v) => v.conflict_type === p.conflict_type);
    return match
      ? { ...match, _title: match.title || t(p.titleKey), _titleEn: match.title_en || t(p.titleEnKey) }
      : { conflict_type: p.conflict_type, _title: t(p.titleKey), _titleEn: t(p.titleEnKey), description: "" };
  });

  return (
    <section id="demo" className="scroll-mt-16 border-t border-border bg-secondary/40">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="max-w-3xl">
          <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.demo.title")}</h2>
          <p className="mt-4 text-base text-muted-foreground leading-relaxed">{t("home.demo.desc")}</p>
        </div>
        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {cards.map((c) => (
            <DemoCard key={c.conflict_type} item={c} />
          ))}
        </div>
      </div>
    </section>
  );
}
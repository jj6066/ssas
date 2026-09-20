import React from "react";
import { ArrowRight } from "lucide-react";
import { t } from "@/lib/i18n";
import { Image } from "@/components/ui/image";

const IMG = "/media/video-gis.jpg";

const STEPS = [
  "home.videoGis.flow1",
  "home.videoGis.flow2",
  "home.videoGis.flow3",
  "home.videoGis.flow4",
  "home.videoGis.flow5",
];

export default function VideoGisSection() {
  return (
    <section className="border-t border-border bg-secondary/40">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="grid items-center gap-12 lg:grid-cols-2">
          <div>
            <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.videoGis.title")}</h2>
            <div className="mt-6 flex flex-wrap items-center gap-2">
              {STEPS.map((s, i) => (
                <React.Fragment key={s}>
                  <span className="inline-flex items-center rounded-md border border-border bg-card px-3 py-1.5 text-sm font-medium">
                    {t(s)}
                  </span>
                  {i < STEPS.length - 1 && <ArrowRight className="h-4 w-4 text-muted-foreground" />}
                </React.Fragment>
              ))}
            </div>
            <p className="mt-6 text-base text-muted-foreground leading-relaxed max-w-xl">{t("home.videoGis.desc")}</p>
          </div>
          <div className="relative">
            <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-border shadow-float">
              <Image src={IMG} alt="交通影片轉換為真實世界座標 GIS 軌跡" className="h-full w-full" fittingType="fill" />
            </div>
            <div className="absolute -bottom-3 left-1/2 -translate-x-1/2 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground shadow-float">
              {t("home.videoGis.label")}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

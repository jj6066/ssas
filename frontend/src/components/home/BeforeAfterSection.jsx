import React from "react";
import { ArrowRight } from "lucide-react";
import { t } from "@/lib/i18n";
import { Image } from "@/components/ui/image";

const IMG = "/media/before-after.jpg";

const ROWS = [
  { label: t("conflict.crossing"), before: 5, after: 3 },
  { label: t("conflict.rearEnd"), before: 4, after: 5 },
  { label: "嚴重事件", before: 5, after: 2 },
];

function Bar({ count, tone }) {
  return (
    <div className="flex gap-1">
      {Array.from({ length: 5 }).map((_, i) => (
        <span
          key={i}
          className={
            "h-6 w-6 rounded-sm " + (i < count ? (tone === "before" ? "bg-destructive/70" : "bg-chart-4/70") : "bg-muted")
          }
        />
      ))}
    </div>
  );
}

export default function BeforeAfterSection() {
  return (
    <section className="border-t border-border">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="max-w-3xl">
          <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.beforeAfter.title")}</h2>
          <p className="mt-4 text-base text-muted-foreground leading-relaxed">{t("home.beforeAfter.desc")}</p>
        </div>
        <div className="mt-10 grid items-center gap-10 lg:grid-cols-2">
          <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-border shadow-float">
            <Image src={IMG} alt="道路改善前後交通衝突比較" className="h-full w-full" fittingType="fill" />
          </div>
          <div className="rounded-xl border border-border bg-card p-6 shadow-soft">
            <div className="grid grid-cols-2 gap-4 text-center">
              <div>
                <p className="text-sm font-semibold text-destructive">{t("home.beforeAfter.before")}</p>
              </div>
              <div>
                <p className="text-sm font-semibold text-chart-4">{t("home.beforeAfter.after")}</p>
              </div>
            </div>
            <div className="mt-5 space-y-4">
              {ROWS.map((r) => (
                <div key={r.label} className="grid grid-cols-[120px_1fr_1fr] items-center gap-3">
                  <span className="text-sm font-medium">{r.label}</span>
                  <Bar count={r.before} tone="before" />
                  <Bar count={r.after} tone="after" />
                </div>
              ))}
            </div>
            <div className="mt-5 flex items-center justify-center gap-2 text-sm font-medium text-muted-foreground">
              {t("home.beforeAfter.before")}
              <ArrowRight className="h-4 w-4 text-accent" />
              {t("home.beforeAfter.improve")}
              <ArrowRight className="h-4 w-4 text-accent" />
              {t("home.beforeAfter.after")}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

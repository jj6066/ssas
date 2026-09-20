import React from "react";
import { CalendarRange, Clock, CalendarDays, Bike, GitCompare, LineChart } from "lucide-react";
import { t } from "@/lib/i18n";

const POINTS = [
  { icon: CalendarRange, key: "home.longTerm.point1" },
  { icon: Clock, key: "home.longTerm.point2" },
  { icon: CalendarDays, key: "home.longTerm.point3" },
  { icon: Bike, key: "home.longTerm.point4" },
  { icon: GitCompare, key: "home.longTerm.point5" },
  { icon: LineChart, key: "home.longTerm.point6" },
];

export default function LongTermSection() {
  return (
    <section className="border-t border-border bg-secondary/40">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="max-w-3xl">
          <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.longTerm.title")}</h2>
          <p className="mt-4 text-base text-muted-foreground leading-relaxed">{t("home.longTerm.desc1")}</p>
          <p className="mt-3 text-base text-muted-foreground leading-relaxed">{t("home.longTerm.desc2")}</p>
        </div>
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {POINTS.map((p) => {
            const Icon = p.icon;
            return (
              <div key={p.key} className="flex items-center gap-3 rounded-lg border border-border bg-card px-4 py-3.5 shadow-soft">
                <div className="flex h-9 w-9 items-center justify-center rounded-md bg-accent/10 text-accent">
                  <Icon className="h-4 w-4" />
                </div>
                <span className="text-sm font-medium">{t(p.key)}</span>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
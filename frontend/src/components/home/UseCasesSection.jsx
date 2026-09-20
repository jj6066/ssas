import React from "react";
import { AlertCircle, Route as Road, TrafficCone, LineChart, Bike, FlaskConical } from "lucide-react";
import { t } from "@/lib/i18n";

const CASES = [
  { icon: AlertCircle, t: "home.useCases.case1Title", d: "home.useCases.case1Desc" },
  { icon: Road, t: "home.useCases.case2Title", d: "home.useCases.case2Desc" },
  { icon: TrafficCone, t: "home.useCases.case3Title", d: "home.useCases.case3Desc" },
  { icon: LineChart, t: "home.useCases.case4Title", d: "home.useCases.case4Desc" },
  { icon: Bike, t: "home.useCases.case5Title", d: "home.useCases.case5Desc" },
  { icon: FlaskConical, t: "home.useCases.case6Title", d: "home.useCases.case6Desc" },
];

export default function UseCasesSection() {
  return (
    <section className="border-t border-border">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.useCases.title")}</h2>
        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {CASES.map((c) => {
            const Icon = c.icon;
            return (
              <div key={c.t} className="rounded-xl border border-border bg-card p-6 shadow-soft hover:shadow-card transition-shadow">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <Icon className="h-5 w-5" strokeWidth={2} />
                </div>
                <h3 className="mt-4 font-display text-base font-semibold">{t(c.t)}</h3>
                <p className="mt-2 text-sm text-muted-foreground leading-relaxed">{t(c.d)}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
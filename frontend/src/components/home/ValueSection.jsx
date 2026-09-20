import React from "react";
import { ShieldAlert, TrendingUp, Database } from "lucide-react";
import { t } from "@/lib/i18n";

const CARDS = [
  { icon: ShieldAlert, titleKey: "home.value.card1Title", descKey: "home.value.card1Desc" },
  { icon: TrendingUp, titleKey: "home.value.card2Title", descKey: "home.value.card2Desc" },
  { icon: Database, titleKey: "home.value.card3Title", descKey: "home.value.card3Desc" },
];

export default function ValueSection() {
  return (
    <section id="intro" className="scroll-mt-16">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="max-w-3xl">
          <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.value.title")}</h2>
          <p className="mt-4 text-base text-muted-foreground leading-relaxed">{t("home.value.desc1")}</p>
          <p className="mt-3 text-base text-muted-foreground leading-relaxed">{t("home.value.desc2")}</p>
        </div>
        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {CARDS.map((c) => {
            const Icon = c.icon;
            return (
              <div key={c.titleKey} className="rounded-xl border border-border bg-card p-6 shadow-soft">
                <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-accent/10 text-accent">
                  <Icon className="h-5 w-5" strokeWidth={2} />
                </div>
                <h3 className="mt-4 font-display text-lg font-semibold">{t(c.titleKey)}</h3>
                <p className="mt-2 text-sm text-muted-foreground leading-relaxed">{t(c.descKey)}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
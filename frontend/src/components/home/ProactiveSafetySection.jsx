import React from "react";
import { ShieldCheck } from "lucide-react";
import { t } from "@/lib/i18n";

export default function ProactiveSafetySection() {
  return (
    <section className="relative overflow-hidden bg-sidebar text-sidebar-foreground">
      <div className="absolute inset-0 opacity-20 [background-image:radial-gradient(circle_at_20%_20%,hsl(var(--accent))_0,transparent_40%),radial-gradient(circle_at_80%_60%,hsl(var(--primary))_0,transparent_45%)]" />
      <div className="relative mx-auto max-w-5xl px-4 sm:px-6 lg:px-8 py-24 text-center">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-xl bg-accent/20 text-accent">
          <ShieldCheck className="h-7 w-7" strokeWidth={2} />
        </div>
        <h2 className="mt-6 font-display text-3xl font-bold leading-tight tracking-tight text-white sm:text-4xl lg:text-5xl">
          {t("home.proactive.title")}
        </h2>
        <p className="mt-6 mx-auto max-w-2xl text-base text-sidebar-foreground/75 leading-relaxed">
          {t("home.proactive.desc")}
        </p>
      </div>
    </section>
  );
}
import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, LayoutDashboard } from "lucide-react";
import { t } from "@/lib/i18n";
import { api } from "@/api/client";

export default function CtaSection() {
  const navigate = useNavigate();
  const start = () => {
    api.auth.isAuthenticated().then((ok) => navigate(ok ? "/dashboard" : "/login")).catch(() => navigate("/login"));
  };
  return (
    <section className="border-t border-border bg-secondary/40">
      <div className="mx-auto max-w-5xl px-4 sm:px-6 lg:px-8 py-24 text-center">
        <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.cta.title")}</h2>
        <p className="mt-5 mx-auto max-w-2xl text-base text-muted-foreground leading-relaxed">{t("home.cta.desc")}</p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <button
            onClick={start}
            className="inline-flex h-11 items-center gap-2 rounded-md bg-primary px-6 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 transition-colors"
          >
            {t("home.cta.primary")} <ArrowRight className="h-4 w-4" />
          </button>
          <button
            onClick={() => navigate("/dashboard")}
            className="inline-flex h-11 items-center gap-2 rounded-md border border-input bg-card px-6 text-sm font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <LayoutDashboard className="h-4 w-4" /> {t("home.cta.secondary")}
          </button>
        </div>
      </div>
    </section>
  );
}

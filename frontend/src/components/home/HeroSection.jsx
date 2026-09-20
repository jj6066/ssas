import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, PlayCircle } from "lucide-react";
import { t } from "@/lib/i18n";
import { api } from "@/api/client";
import { Image } from "@/components/ui/image";

const HERO_IMG = "/media/hero.jpg";

export default function HeroSection() {
  const navigate = useNavigate();
  const start = () => {
    api.auth.isAuthenticated().then((ok) => navigate(ok ? "/dashboard" : "/login")).catch(() => navigate("/login"));
  };
  return (
    <section className="relative overflow-hidden">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 pt-16 pb-20 lg:pt-24 lg:pb-28">
        <div className="grid items-center gap-12 lg:grid-cols-2">
          <div>
            <span className="inline-flex items-center rounded-full border border-border bg-card px-3 py-1 text-xs font-medium text-muted-foreground">
              {t("app.nameZh")} · {t("app.nameEn")}
            </span>
            <h1 className="mt-5 font-display text-4xl font-bold leading-tight tracking-tight sm:text-5xl lg:text-6xl">
              {t("home.hero.title")}
            </h1>
            <p className="mt-4 text-lg font-semibold text-accent">{t("home.hero.subtitle")}</p>
            <p className="mt-4 text-base text-muted-foreground leading-relaxed max-w-xl">{t("home.hero.desc1")}</p>
            <p className="mt-3 text-base text-muted-foreground leading-relaxed max-w-xl">{t("home.hero.desc2")}</p>
            <div className="mt-8 flex flex-wrap gap-3">
              <button
                onClick={start}
                className="inline-flex h-11 items-center gap-2 rounded-md bg-primary px-6 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 transition-colors"
              >
                {t("home.hero.ctaPrimary")} <ArrowRight className="h-4 w-4" />
              </button>
              <a
                href="#demo"
                className="inline-flex h-11 items-center gap-2 rounded-md border border-input bg-card px-6 text-sm font-semibold text-foreground hover:bg-muted transition-colors"
              >
                <PlayCircle className="h-4 w-4" /> {t("home.hero.ctaSecondary")}
              </a>
            </div>
          </div>
          <div className="relative">
            <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-border shadow-float">
              <Image
                src={HERO_IMG}
                alt="臺灣都市路口車輛軌跡與交通衝突分析"
                className="h-full w-full"
                fittingType="fill"
              />
              <div className="absolute bottom-3 left-3 rounded-md bg-background/80 backdrop-blur px-2.5 py-1 text-[11px] font-medium text-foreground/80 border border-border">
                Vehicle Trajectory · Conflict Point
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

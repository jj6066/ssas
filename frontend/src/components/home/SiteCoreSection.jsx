import React from "react";
import { Quote } from "lucide-react";
import { t } from "@/lib/i18n";
import { Image } from "@/components/ui/image";

const IMG = "/media/site-core.jpg";

export default function SiteCoreSection() {
  return (
    <section className="border-t border-border">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-20">
        <div className="grid items-center gap-12 lg:grid-cols-2">
          <div className="relative order-2 lg:order-1">
            <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-border shadow-float">
              <Image src={IMG} alt="同一地點長期觀測累積道路安全資料" className="h-full w-full" fittingType="fill" />
            </div>
          </div>
          <div className="order-1 lg:order-2">
            <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{t("home.siteCore.title")}</h2>
            <p className="mt-5 text-base text-muted-foreground leading-relaxed">{t("home.siteCore.desc1")}</p>
            <p className="mt-3 text-base text-muted-foreground leading-relaxed">{t("home.siteCore.desc2")}</p>
            <p className="mt-3 text-base text-muted-foreground leading-relaxed">{t("home.siteCore.desc3")}</p>
            <blockquote className="mt-6 rounded-lg border-l-4 border-accent bg-accent/5 pl-4 py-3">
              <Quote className="h-4 w-4 text-accent mb-1" />
              <p className="font-display text-base font-semibold leading-relaxed">{t("home.siteCore.quote")}</p>
            </blockquote>
          </div>
        </div>
      </div>
    </section>
  );
}

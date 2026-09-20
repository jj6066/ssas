import React from "react";
import { Gauge } from "lucide-react";
import { t } from "@/lib/i18n";

export default function AuthLayout({ icon: Icon, title, subtitle, footer, children }) {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-background px-4 py-10">
      {/* 品牌 */}
      <div className="flex items-center gap-3 mb-8">
        <div className="flex items-center justify-center w-12 h-12 rounded-xl bg-primary text-primary-foreground shadow-float">
          <Gauge className="w-6 h-6" strokeWidth={2.2} />
        </div>
        <div className="leading-tight">
          <div className="font-display text-xl font-bold tracking-tight text-foreground">
            {t("app.name")}
          </div>
          <div className="text-xs text-muted-foreground font-medium">{t("app.nameZh")}</div>
        </div>
      </div>

      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted text-primary mb-4">
            <Icon className="w-7 h-7" aria-hidden="true" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground font-display">{title}</h1>
          {subtitle && <p className="text-muted-foreground mt-2 text-sm">{subtitle}</p>}
        </div>
        <div className="bg-card rounded-2xl shadow-card border border-border p-7">
          {children}
        </div>
        {footer && (
          <p className="text-center text-sm text-muted-foreground mt-6">{footer}</p>
        )}
        <p className="text-center text-xs text-muted-foreground/70 mt-6 leading-relaxed">
          {t("app.tagline")}
        </p>
      </div>
    </div>
  );
}
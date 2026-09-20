import React from "react";
import { Link } from "react-router-dom";
import { Gauge } from "lucide-react";
import { t } from "@/lib/i18n";

export default function PublicFooter() {
  const links = [
    { to: "/", label: t("home.nav.home") },
    { to: "/#intro", label: t("home.nav.intro") },
    { to: "/#demo", label: t("home.nav.demo") },
    { to: "/dashboard", label: t("home.nav.dashboard") },
    { to: "/login", label: t("home.nav.login") },
    { to: "/privacy", label: t("home.footer.privacy") },
    { to: "/terms", label: t("home.footer.terms") },
  ];
  return (
    <footer className="border-t border-border bg-sidebar text-sidebar-foreground">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-12">
        <div className="grid gap-10 md:grid-cols-3">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent text-accent-foreground">
                <Gauge className="h-5 w-5" strokeWidth={2.2} />
              </div>
              <div className="leading-tight">
                <div className="font-display text-base font-bold text-white">{t("app.name")}</div>
                <div className="text-[10px] text-sidebar-foreground/70">{t("app.nameZh")}</div>
              </div>
            </div>
            <p className="mt-4 text-xs text-sidebar-foreground/60 leading-relaxed">{t("home.footer.desc")}</p>
            <p className="mt-2 text-[10px] text-sidebar-foreground/40">{t("app.nameEn")}</p>
          </div>
          <div className="md:col-span-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-sidebar-foreground/50">{t("app.name")}</p>
            <nav className="mt-4 flex flex-wrap gap-x-6 gap-y-2">
              {links.map((l) => (
                <Link
                  key={l.to + l.label}
                  to={l.to}
                  className="text-sm text-sidebar-foreground/70 hover:text-white transition-colors"
                >
                  {l.label}
                </Link>
              ))}
            </nav>
          </div>
        </div>
        <div className="mt-10 pt-6 border-t border-sidebar-border/60 flex flex-col sm:flex-row items-center justify-between gap-3">
          <p className="text-[11px] text-sidebar-foreground/50">© 2026 AI-SSAS · {t("app.nameFull")}</p>
          <p className="text-[11px] text-sidebar-foreground/40">{t("app.nameEn")}</p>
        </div>
      </div>
    </footer>
  );
}
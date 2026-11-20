import React from "react";
import { NavLink, Link } from "react-router-dom";
import {
  LayoutDashboard,
  MapPinned,
  UserCircle,
  Settings,
  ArrowLeft,
  Gauge,
} from "lucide-react";
import { t } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { cn } from "@/lib/utils";

const mainItems = [
  { to: "/", icon: ArrowLeft, label: "回首頁" },
  { to: "/dashboard", icon: LayoutDashboard, label: "儀表板" },
  { to: "/sites", icon: MapPinned, label: "調查地點" },
];

const bottomItems = [
  { to: "/account", icon: UserCircle, label: "我的帳號" },
  { to: "/settings", icon: Settings, label: "系統設定" },
];

export default function AppSidebar({ open, onClose }) {
  const { user } = useAuth();
  const renderItem = (item) => {
    const Icon = item.icon;
    if (item.to === "/settings" && user?.is_system_admin !== true) return (
      <button key={item.to} type="button" disabled title="僅限系統管理員" className="flex cursor-not-allowed items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-sidebar-foreground/40">
        <Icon className="h-[18px] w-[18px] shrink-0" /><span>{item.label}</span>
      </button>
    );
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.to === "/"}
        onClick={onClose}
        className={({ isActive }) =>
          cn(
            "group flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
            isActive
              ? "bg-sidebar-accent text-white shadow-sm"
              : "text-sidebar-foreground/80 hover:bg-sidebar-accent/50 hover:text-white"
          )
        }
      >
        <Icon className="h-[18px] w-[18px] shrink-0" strokeWidth={2} />
        <span>{item.label}</span>
      </NavLink>
    );
  };

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-foreground/40 backdrop-blur-sm lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        className={cn(
          "fixed top-0 z-40 flex h-screen w-72 shrink-0 flex-col bg-sidebar text-sidebar-foreground transition-transform duration-300 lg:sticky lg:h-14 lg:w-full lg:translate-x-0 lg:flex-row lg:items-center lg:border-b lg:border-sidebar-border/60",
          open ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="border-b border-sidebar-border/60 px-6 py-6 lg:border-b-0 lg:border-r lg:px-5 lg:py-0">
          <Link to="/dashboard" className="flex items-center gap-3" onClick={onClose}>
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent text-accent-foreground shadow-float lg:h-9 lg:w-9 lg:rounded-lg">
              <Gauge className="h-6 w-6 lg:h-5 lg:w-5" strokeWidth={2.2} />
            </div>
            <div className="leading-tight">
              <div className="font-display text-lg font-bold tracking-tight text-white lg:text-base">{t("app.name")}</div>
              <div className="text-[11px] font-medium tracking-wide text-sidebar-foreground/70 lg:hidden">
                {t("app.nameZh")}
              </div>
            </div>
          </Link>
        </div>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 py-4 lg:flex lg:items-center lg:gap-1 lg:space-y-0 lg:overflow-visible lg:px-4 lg:py-0">
          {mainItems.map(renderItem)}
        </nav>

        <div className="border-t border-sidebar-border/60 px-3 py-3 lg:flex lg:items-center lg:gap-1 lg:border-l lg:border-t-0 lg:px-4 lg:py-0">
          {bottomItems.map(renderItem)}
        </div>

        <div className="border-t border-sidebar-border/60 px-5 py-4 lg:hidden">
          <p className="text-[10px] text-sidebar-foreground/40">© 2026 AI-SSAS</p>
        </div>
      </aside>
    </>
  );
}

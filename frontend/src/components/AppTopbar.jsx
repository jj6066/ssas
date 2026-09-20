import React, { useState, useRef, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Menu, Search, ChevronDown, LogOut, User, Settings as SettingsIcon, Bell } from "lucide-react";
import { api } from "@/api/client";
import { useAuth } from "@/lib/AuthContext";
import { t } from "@/lib/i18n";

export default function AppTopbar({ onMenuClick }) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef(null);

  useEffect(() => {
    const handler = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const handleLogout = async () => {
    await api.auth.logout();
  };

  const initials = (user?.full_name || user?.email || "U")
    .charAt(0)
    .toUpperCase();

  return (
    <header className="sticky top-0 z-20 flex items-center gap-3 h-16 px-4 sm:px-6 bg-background/80 backdrop-blur-md border-b border-border">
      <button
        onClick={onMenuClick}
        className="lg:hidden p-2 -ml-2 rounded-lg hover:bg-muted text-foreground"
        aria-label="選單"
      >
        <Menu className="w-5 h-5" />
      </button>

      {/* 搜尋 */}
      <div className="hidden md:flex items-center flex-1 max-w-md">
        <div className="relative w-full">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder={t("action.search") + "專案、地點、衝突..."}
            className="w-full h-10 pl-10 pr-4 rounded-lg bg-muted/60 border border-transparent text-sm placeholder:text-muted-foreground focus:outline-none focus:bg-card focus:border-border transition-colors"
          />
        </div>
      </div>

      <div className="flex-1 md:hidden" />

      {/* 通知 */}
      <button className="relative p-2.5 rounded-lg hover:bg-muted text-foreground" aria-label="通知">
        <Bell className="w-5 h-5" />
        <span className="absolute top-2 right-2.5 w-2 h-2 rounded-full bg-accent ring-2 ring-background" />
      </button>

      {/* 使用者選單 */}
      <div className="relative" ref={menuRef}>
        <button
          onClick={() => setMenuOpen((v) => !v)}
          className="flex items-center gap-2.5 pl-1 pr-2 py-1 rounded-full hover:bg-muted transition-colors"
        >
          <div className="flex items-center justify-center w-9 h-9 rounded-full bg-primary text-primary-foreground text-sm font-semibold">
            {initials}
          </div>
          <span className="hidden sm:block text-sm font-medium text-foreground max-w-[140px] truncate">
            {user?.full_name || user?.email?.split("@")[0] || t("action.myAccount")}
          </span>
          <ChevronDown className="hidden sm:block w-4 h-4 text-muted-foreground" />
        </button>

        {menuOpen && (
          <div className="absolute right-0 mt-2 w-60 rounded-xl bg-card border border-border shadow-float py-2 animate-in fade-in-0 zoom-in-95">
            <div className="px-4 py-3 border-b border-border">
              <p className="text-sm font-semibold text-foreground truncate">
                {user?.full_name || "使用者"}
              </p>
              <p className="text-xs text-muted-foreground truncate">{user?.email}</p>
            </div>
            <button
              onClick={() => { setMenuOpen(false); navigate("/account"); }}
              className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-foreground hover:bg-muted transition-colors"
            >
              <User className="w-4 h-4 text-muted-foreground" />
              {t("action.myAccount")}
            </button>
            <button
              onClick={() => { setMenuOpen(false); navigate("/settings"); }}
              className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-foreground hover:bg-muted transition-colors"
            >
              <SettingsIcon className="w-4 h-4 text-muted-foreground" />
              {t("action.userSettings")}
            </button>
            <div className="my-1 border-t border-border" />
            <button
              onClick={handleLogout}
              className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-destructive hover:bg-destructive/5 transition-colors"
            >
              <LogOut className="w-4 h-4" />
              {t("action.logout")}
            </button>
          </div>
        )}
      </div>
    </header>
  );
}

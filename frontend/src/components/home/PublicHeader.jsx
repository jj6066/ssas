import React, { useState, useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Menu, X, Gauge } from "lucide-react";
import { t } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { useAuth } from "@/lib/AuthContext";

export default function PublicHeader() {
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const navigate = useNavigate();
  const { user, isAuthenticated, logout } = useAuth();
  const displayName = user?.full_name || user?.email?.split("@")[0] || t("action.myAccount");

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    window.addEventListener("scroll", onScroll);
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const goStart = () => {
    setOpen(false);
    if (isAuthenticated) navigate("/dashboard");
    else navigate("/login");
  };

  const handleLogout = async () => {
    setOpen(false);
    await logout();
  };

  const links = [
    { to: "/", label: t("home.nav.home") },
    { to: "/#intro", label: t("home.nav.intro") },
    { to: "/#demo", label: t("home.nav.demo") },
    { to: "/dashboard", label: t("home.nav.dashboard") },
  ];

  return (
    <header
      className={cn(
        "sticky top-0 z-50 w-full transition-colors",
        scrolled ? "bg-background/90 backdrop-blur-md border-b border-border" : "bg-background/40 backdrop-blur-sm"
      )}
    >
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex h-16 items-center justify-between">
          <Link to="/" className="flex items-center gap-2.5" onClick={() => setOpen(false)}>
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Gauge className="h-5 w-5" strokeWidth={2.2} />
            </div>
            <div className="leading-tight">
              <div className="font-display text-base font-bold tracking-tight">{t("app.name")}</div>
              <div className="text-[10px] text-muted-foreground font-medium">{t("app.nameZh")}</div>
            </div>
          </Link>

          <nav className="hidden md:flex items-center gap-1">
            {links.map((l) => (
              <Link
                key={l.to}
                to={l.to}
                className="px-3 py-2 text-sm font-medium text-foreground/80 hover:text-primary rounded-md transition-colors"
              >
                {l.label}
              </Link>
            ))}
            {isAuthenticated ? (
              <>
                <Link
                  to="/dashboard"
                  className="ml-2 max-w-40 truncate px-3 py-2 text-sm font-medium text-foreground/80 hover:text-primary rounded-md transition-colors"
                  title={user?.email}
                >
                  {displayName}
                </Link>
                <button
                  onClick={handleLogout}
                  className="ml-1 inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90 transition-colors"
                >
                  {t("action.logout")}
                </button>
              </>
            ) : (
              <>
                <Link
                  to="/login"
                  className="ml-2 px-3 py-2 text-sm font-medium text-foreground/80 hover:text-primary rounded-md transition-colors"
                >
                  {t("home.nav.login")}
                </Link>
                <button
                  onClick={goStart}
                  className="ml-1 inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90 transition-colors"
                >
                  {t("home.nav.getStarted")}
                </button>
              </>
            )}
          </nav>

          <button
            className="md:hidden inline-flex h-9 w-9 items-center justify-center rounded-md text-foreground"
            onClick={() => setOpen((v) => !v)}
            aria-label="menu"
          >
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {open && (
        <div className="md:hidden border-t border-border bg-background">
          <div className="px-4 py-3 space-y-1">
            {links.map((l) => (
              <Link
                key={l.to}
                to={l.to}
                className="block px-3 py-2 text-sm font-medium rounded-md hover:bg-muted"
                onClick={() => setOpen(false)}
              >
                {l.label}
              </Link>
            ))}
            {isAuthenticated ? (
              <>
                <Link
                  to="/dashboard"
                  className="block px-3 py-2 text-sm font-medium rounded-md hover:bg-muted"
                  onClick={() => setOpen(false)}
                >
                  {displayName}
                </Link>
                <button
                  onClick={handleLogout}
                  className="mt-1 w-full inline-flex h-10 items-center justify-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
                >
                  {t("action.logout")}
                </button>
              </>
            ) : (
              <>
                <Link
                  to="/login"
                  className="block px-3 py-2 text-sm font-medium rounded-md hover:bg-muted"
                  onClick={() => setOpen(false)}
                >
                  {t("home.nav.login")}
                </Link>
                <button
                  onClick={goStart}
                  className="mt-1 w-full inline-flex h-10 items-center justify-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
                >
                  {t("home.nav.getStarted")}
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </header>
  );
}

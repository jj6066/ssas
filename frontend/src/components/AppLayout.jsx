import React, { useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import AppSidebar from "@/components/AppSidebar";
import AppTopbar from "@/components/AppTopbar";
import ChatWidget from "@/components/ChatWidget";

export default function AppLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();
  const isProjectResult = /^\/sites\/[^/]+\/projects\/[^/]+\/?$/.test(location.pathname);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <div className="lg:hidden">
        <AppTopbar onMenuClick={() => setSidebarOpen(true)} />
      </div>
      <AppSidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <main className={isProjectResult ? "mx-auto w-full max-w-[1920px] flex-1 p-3 sm:p-4 lg:p-4" : "mx-auto w-full max-w-[1920px] flex-1 p-4 lg:p-5"}>
        <Outlet />
      </main>
      <ChatWidget />
    </div>
  );
}

import { Toaster } from "@/components/ui/toaster";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClientInstance } from "@/lib/query-client";
import { BrowserRouter as Router, Navigate, Route, Routes } from "react-router-dom";
import PageNotFound from "./lib/PageNotFound";
import { AuthProvider, useAuth } from "@/lib/AuthContext";
import UserNotRegisteredError from "@/components/UserNotRegisteredError";
import ScrollToTop from "./components/ScrollToTop";
import ProtectedRoute from "@/components/ProtectedRoute";
import AppLayout from "@/components/AppLayout";
import Dashboard from "@/pages/Dashboard";
import Sites from "@/pages/Sites";
import SiteDetail from "@/pages/SiteDetail";
import ProjectResult from "@/pages/ProjectResult";
import ProjectCalibration from "@/pages/ProjectCalibration";
import Settings from "@/pages/Settings";
import Account from "@/pages/Account";
import Login from "@/pages/Login";
import Register from "@/pages/Register";
import ForgotPassword from "@/pages/ForgotPassword";
import ResetPassword from "@/pages/ResetPassword";
import Home from "@/pages/Home";

const AuthenticatedApp = () => {
  const { isLoadingAuth, isLoadingPublicSettings, authError, navigateToLogin } = useAuth();

  if (isLoadingPublicSettings || isLoadingAuth) {
    return (
      <div className="fixed inset-0 flex items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-slate-200 border-t-slate-800" />
      </div>
    );
  }

  if (authError) {
    if (authError.type === "user_not_registered") return <UserNotRegisteredError />;
    if (authError.type === "auth_required") {
      navigateToLogin();
      return null;
    }
  }

  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />

      <Route element={<ProtectedRoute unauthenticatedElement={<Navigate to="/login" replace />} />}>
        <Route element={<AppLayout />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/sites" element={<Sites />} />
          <Route path="/sites/:id" element={<SiteDetail />} />
          <Route path="/sites/:siteId/projects/:projectId/calibration" element={<ProjectCalibration />} />
          <Route path="/sites/:siteId/projects/:projectId" element={<ProjectResult />} />
          <Route path="/account" element={<Account />} />
          <Route path="/settings" element={<Settings />} />

          {/* V1.5: legacy flat modules now live inside Site / Project. */}
          <Route path="/projects" element={<Navigate to="/sites" replace />} />
          <Route path="/videos" element={<Navigate to="/sites" replace />} />
          <Route path="/jobs" element={<Navigate to="/sites" replace />} />
          <Route path="/trajectories" element={<Navigate to="/sites" replace />} />
          <Route path="/track-qa" element={<Navigate to="/sites" replace />} />
          <Route path="/safety-assessment" element={<Navigate to="/sites" replace />} />
          <Route path="/conflicts" element={<Navigate to="/sites" replace />} />
          <Route path="/comparison" element={<Navigate to="/sites" replace />} />
          <Route path="/reports" element={<Navigate to="/sites" replace />} />
          <Route path="/team" element={<Navigate to="/settings" replace />} />
        </Route>
      </Route>

      <Route path="*" element={<PageNotFound />} />
    </Routes>
  );
};

export default function App() {
  return (
    <AuthProvider>
      <QueryClientProvider client={queryClientInstance}>
        <Router>
          <ScrollToTop />
          <AuthenticatedApp />
        </Router>
        <Toaster />
      </QueryClientProvider>
    </AuthProvider>
  );
}

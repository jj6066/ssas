import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/api/client";
import { ACCOUNT_DISABLED_EVENT } from "@/lib/accountDisabled";
import { queryClientInstance } from "@/lib/query-client";

const AuthContext = createContext();

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isLoadingAuth, setIsLoadingAuth] = useState(true);
  const [authError, setAuthError] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);

  const checkUserAuth = useCallback(async () => {
    setIsLoadingAuth(true);
    setAuthError(null);
    try {
      const currentUser = await api.auth.me();
      setUser(currentUser);
      setIsAuthenticated(true);
    } catch (error) {
      setUser(null);
      setIsAuthenticated(false);
      if (error.status && ![401, 403].includes(error.status)) {
        setAuthError({ type: "api_unavailable", message: error.message });
      }
    } finally {
      setIsLoadingAuth(false);
      setAuthChecked(true);
    }
  }, []);

  useEffect(() => {
    const onDisabled = () => {
      setUser(null);
      setIsAuthenticated(false);
      setIsLoadingAuth(false);
      setAuthChecked(true);
      queryClientInstance.clear();
    };
    window.addEventListener(ACCOUNT_DISABLED_EVENT, onDisabled);
    checkUserAuth();
    return () => window.removeEventListener(ACCOUNT_DISABLED_EVENT, onDisabled);
  }, [checkUserAuth]);

  const logout = useCallback(() => api.auth.logout(), []);
  const navigateToLogin = useCallback(() => api.auth.redirectToLogin(), []);

  return (
    <AuthContext.Provider value={{
      user,
      isAuthenticated,
      isLoadingAuth,
      isLoadingPublicSettings: false,
      authError,
      appPublicSettings: null,
      authChecked,
      logout,
      navigateToLogin,
      checkUserAuth,
      checkAppState: checkUserAuth,
    }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within an AuthProvider");
  return context;
};

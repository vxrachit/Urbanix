"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, getStoredToken, setStoredToken, urbanixApi } from "./api";
import type { AuthUser } from "./types";

interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  loading: boolean;
  error: string | null;
  loginWithCredentials: (email: string, password: string) => Promise<AuthUser>;
  loginWithToken: (bearerToken: string) => Promise<AuthUser>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const verifySession = useCallback(async (tok: string): Promise<AuthUser> => {
    const adminUser = await urbanixApi.getAdminMe(tok);
    return adminUser;
  }, []);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      const saved = getStoredToken();
      if (!saved) {
        if (active) setLoading(false);
        return;
      }
      try {
        const verified = await verifySession(saved);
        if (active) {
          setToken(saved);
          setUser(verified);
          setError(null);
        }
      } catch (err) {
        setStoredToken(null);
        if (active) {
          setToken(null);
          setUser(null);
          if (err instanceof ApiError && err.status !== 401) {
            setError(err.detail);
          }
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    bootstrap();
    return () => {
      active = false;
    };
  }, [verifySession]);

  const loginWithCredentials = useCallback(async (email: string, password: string) => {
    setError(null);
    const res = await urbanixApi.adminLogin(email, password);
    if (!res.access_token || !res.user) {
      throw new ApiError(401, "Invalid authentication response from server");
    }
    setStoredToken(res.access_token);
    setToken(res.access_token);
    setUser(res.user);
    return res.user;
  }, []);

  const loginWithToken = useCallback(
    async (bearerToken: string) => {
      setError(null);
      const cleanToken = bearerToken.replace(/^Bearer\s+/i, "").trim();
      if (!cleanToken) {
        throw new ApiError(400, "Please enter a valid JWT Bearer token");
      }
      const verified = await verifySession(cleanToken);
      setStoredToken(cleanToken);
      setToken(cleanToken);
      setUser(verified);
      return verified;
    },
    [verifySession]
  );

  const logout = useCallback(() => {
    setStoredToken(null);
    setToken(null);
    setUser(null);
    setError(null);
  }, []);

  const refreshUser = useCallback(async () => {
    const currentToken = getStoredToken();
    if (!currentToken) return;
    try {
      const verified = await verifySession(currentToken);
      setUser(verified);
    } catch {
      logout();
    }
  }, [logout, verifySession]);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        error,
        loginWithCredentials,
        loginWithToken,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider");
  }
  return ctx;
}

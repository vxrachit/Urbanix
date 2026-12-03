"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  Cpu,
  KeyRound,
  Lock,
  Mail,
  ShieldCheck,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { DetectorHealthResponse, HealthStatus } from "@/lib/types";
import { Badge, statusTone } from "@/components/ui/Badge";

export function AdminLoginGate() {
  const { loginWithCredentials, loginWithToken } = useAuth();
  const [mode, setMode] = useState<"credentials" | "token">("credentials");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [bearerToken, setBearerToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [apiHealth, setApiHealth] = useState<HealthStatus | null>(null);
  const [detectorHealth, setDetectorHealth] =
    useState<DetectorHealthResponse | null>(null);

  useEffect(() => {
    urbanixApi.getHealth().then(setApiHealth).catch(() => setApiHealth(null));
    urbanixApi
      .getDetectorHealth()
      .then(setDetectorHealth)
      .catch(() => setDetectorHealth(null));
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "credentials") {
        await loginWithCredentials(email.trim(), password);
      } else {
        await loginWithToken(bearerToken);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("Authentication failed");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-[#090d16] px-4 py-10">
      {/* Ambient radial lighting */}
      <div className="pointer-events-none absolute -top-40 left-1/4 h-96 w-96 rounded-full bg-cyan-500/10 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-40 right-1/4 h-96 w-96 rounded-full bg-blue-600/10 blur-3xl" />

      <div className="relative w-full max-w-md space-y-6 animate-fade-in">
        {/* Brand header */}
        <div className="flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-cyan-500 to-blue-600 text-lg font-bold text-white shadow-lg shadow-cyan-500/25">
            U
          </div>
          <h1 className="mt-4 text-2xl font-bold tracking-tight text-slate-100">
            Urbanix Admin Console
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Sign in with an active administrator account to manage potholes,
            reports, pipelines, and RBAC roles.
          </p>
        </div>

        {/* Live Telemetry Strip */}
        <div className="grid grid-cols-2 gap-2.5">
          <div className="flex items-center justify-between rounded-xl border border-white/[0.08] bg-[#0f1624]/90 px-3.5 py-2.5">
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Activity className="h-3.5 w-3.5 text-cyan-400" />
              <span>API</span>
            </div>
            <Badge
              tone={apiHealth ? statusTone(apiHealth.status) : "neutral"}
              dot
            >
              {apiHealth ? `v${apiHealth.version}` : "Checking"}
            </Badge>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-white/[0.08] bg-[#0f1624]/90 px-3.5 py-2.5">
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Cpu className="h-3.5 w-3.5 text-emerald-400" />
              <span>YOLOv8s</span>
            </div>
            <Badge
              tone={
                detectorHealth ? statusTone(detectorHealth.status) : "neutral"
              }
              dot
            >
              {detectorHealth ? detectorHealth.status : "Checking"}
            </Badge>
          </div>
        </div>

        {/* Login Card */}
        <div className="rounded-2xl border border-white/[0.09] bg-[#0f1624]/95 p-6 shadow-2xl backdrop-blur-xl">
          <div className="mb-5 grid grid-cols-2 rounded-xl border border-white/[0.06] bg-[#090d16] p-1">
            <button
              type="button"
              onClick={() => {
                setMode("credentials");
                setError(null);
              }}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition ${
                mode === "credentials"
                  ? "bg-white/[0.08] text-slate-100 shadow-sm"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Admin Login
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("token");
                setError(null);
              }}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition ${
                mode === "token"
                  ? "bg-white/[0.08] text-slate-100 shadow-sm"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <KeyRound className="h-3.5 w-3.5" />
              Bearer JWT
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "credentials" ? (
              <>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Administrator Email
                  </label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="admin@urbanix.local"
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2.5 pl-9 pr-3.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                    />
                  </div>
                </div>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Password
                  </label>
                  <div className="relative">
                    <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                    <input
                      type="password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••••••"
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2.5 pl-9 pr-3.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                    />
                  </div>
                </div>
              </>
            ) : (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">
                  Supabase Admin JWT Token
                </label>
                <textarea
                  rows={4}
                  required
                  value={bearerToken}
                  onChange={(e) => setBearerToken(e.target.value)}
                  placeholder="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
                  className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-3 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                />
                <p className="mt-1.5 text-[11px] text-slate-500">
                  Verified strictly against{" "}
                  <code className="text-slate-300">GET /api/v1/admin/me</code>.
                </p>
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-cyan-500/25 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Verifying session..." : "Sign in to Console"}
            </button>
          </form>
        </div>

        <p className="text-center text-xs text-slate-500">
          Connected to{" "}
          <span className="font-mono text-slate-400">
            urbanix-api.vxrachit.is-a.dev
          </span>
        </p>
      </div>
    </div>
  );
}

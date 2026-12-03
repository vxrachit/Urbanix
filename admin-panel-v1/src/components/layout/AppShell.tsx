"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  Cpu,
  FileSearch,
  Film,
  LayoutDashboard,
  LogOut,
  MapPin,
  Menu,
  Shield,
  Sparkles,
  X,
} from "lucide-react";
import { urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { DetectorHealthResponse, HealthStatus } from "@/lib/types";
import { AdminLoginGate } from "@/components/auth/AdminLoginGate";
import { Badge, statusTone } from "@/components/ui/Badge";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/potholes", label: "Pothole Issues", icon: MapPin },
  { href: "/reports", label: "Reports & Spatial", icon: FileSearch },
  { href: "/pipeline", label: "Detection Pipeline", icon: Sparkles },
  { href: "/video-surveys", label: "Video Surveys", icon: Film },
  { href: "/admins", label: "Admins & RBAC", icon: Shield },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, loading, logout } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [apiHealth, setApiHealth] = useState<HealthStatus | null>(null);
  const [detectorHealth, setDetectorHealth] =
    useState<DetectorHealthResponse | null>(null);

  useEffect(() => {
    let mounted = true;
    const fetchHealth = () => {
      urbanixApi
        .getHealth()
        .then((res) => mounted && setApiHealth(res))
        .catch(() => mounted && setApiHealth(null));
      urbanixApi
        .getDetectorHealth()
        .then((res) => mounted && setDetectorHealth(res))
        .catch(() => mounted && setDetectorHealth(null));
    };
    fetchHealth();
    const timer = setInterval(fetchHealth, 60000);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, []);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#090d16]">
        <div className="flex flex-col items-center gap-3">
          <div className="h-9 w-9 animate-spin rounded-full border-2 border-cyan-500 border-t-transparent" />
          <p className="text-xs font-medium text-slate-400">
            Verifying administrator session...
          </p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <AdminLoginGate />;
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between">
      <div>
        {/* Brand */}
        <div className="flex h-16 items-center justify-between border-b border-white/[0.06] px-4">
          <Link href="/" className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-blue-600 text-sm font-bold text-white shadow-md shadow-cyan-500/20">
              U
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <span className="block text-sm font-bold tracking-tight text-slate-100 truncate">
                  Urbanix
                </span>
                <span className="block text-[10px] font-medium uppercase tracking-widest text-cyan-400">
                  Admin Console
                </span>
              </div>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:flex h-7 w-7 items-center justify-center rounded-md text-slate-400 hover:bg-white/[0.06] hover:text-slate-100"
            aria-label="Toggle sidebar"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="lg:hidden rounded-md p-1 text-slate-400 hover:text-slate-100"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Navigation */}
        <nav className="space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                title={collapsed ? item.label : undefined}
                className={`group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
                  active
                    ? "bg-cyan-500/12 text-cyan-300 border border-cyan-500/25 shadow-sm"
                    : "text-slate-400 border border-transparent hover:bg-white/[0.04] hover:text-slate-100"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active
                      ? "text-cyan-400"
                      : "text-slate-400 group-hover:text-slate-200"
                  }`}
                />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </Link>
            );
          })}
        </nav>
      </div>

      {/* User & Sign Out */}
      <div className="border-t border-white/[0.06] p-3 space-y-2.5">
        {!collapsed && (
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-xs font-semibold text-slate-200">
                {user.full_name || user.email}
              </span>
              <Badge tone={statusTone(user.admin_role)}>
                {user.admin_role || "admin"}
              </Badge>
            </div>
            <p className="mt-0.5 truncate text-[11px] text-slate-400">
              {user.email}
            </p>
          </div>
        )}
        <button
          type="button"
          onClick={logout}
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-rose-500/30 hover:bg-rose-500/10 hover:text-rose-200"
        >
          <LogOut className="h-3.5 w-3.5 shrink-0" />
          {!collapsed && <span>Sign out</span>}
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#090d16]">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden lg:flex flex-col shrink-0 border-r border-white/[0.07] bg-[#0c121e] transition-all duration-200 ${
          collapsed ? "w-[72px]" : "w-64"
        }`}
      >
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-64 flex-col border-r border-white/[0.08] bg-[#0c121e]">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top bar */}
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-4 border-b border-white/[0.06] bg-[#090d16]/85 px-4 sm:px-6 backdrop-blur-md">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden rounded-lg border border-white/[0.08] p-2 text-slate-300 hover:bg-white/[0.05]"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-400">
              <span className="font-mono text-slate-500">Backend:</span>
              <span className="font-mono text-slate-300">
                urbanix-api.vxrachit.is-a.dev
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <div className="flex items-center gap-1.5 rounded-lg border border-white/[0.07] bg-white/[0.02] px-2.5 py-1.5 text-xs">
              <Activity className="h-3.5 w-3.5 text-cyan-400" />
              <span className="hidden sm:inline text-slate-400">API</span>
              <Badge
                tone={apiHealth ? statusTone(apiHealth.status) : "rose"}
                dot
              >
                {apiHealth ? `v${apiHealth.version}` : "Offline"}
              </Badge>
            </div>
            <div className="flex items-center gap-1.5 rounded-lg border border-white/[0.07] bg-white/[0.02] px-2.5 py-1.5 text-xs">
              <Cpu className="h-3.5 w-3.5 text-emerald-400" />
              <span className="hidden sm:inline text-slate-400">Detector</span>
              <Badge
                tone={
                  detectorHealth
                    ? statusTone(detectorHealth.status)
                    : "neutral"
                }
                dot
              >
                {detectorHealth?.status || "Unknown"}
              </Badge>
            </div>
          </div>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mx-auto max-w-7xl animate-fade-in">{children}</div>
        </main>
      </div>
    </div>
  );
}

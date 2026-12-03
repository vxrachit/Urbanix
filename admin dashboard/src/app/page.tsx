"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Cpu,
  FileSearch,
  GitMerge,
  Layers,
  MapPin,
  RefreshCw,
  Shield,
  Sparkles,
  Users,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type {
  AdminPothole,
  AdminUser,
  DetectorHealthResponse,
  HealthStatus,
  SystemStats,
} from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { DonutChart, HorizontalBarChart } from "@/components/ui/Charts";
import { StatCard } from "@/components/ui/StatCard";

function formatRelative(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

export default function OverviewPage() {
  const { user } = useAuth();
  const [stats, setStats] = useState<SystemStats | null>(null);
  const [potholes, setPotholes] = useState<AdminPothole[] | null>(null);
  const [potholesError, setPotholesError] = useState<string | null>(null);
  const [admins, setAdmins] = useState<AdminUser[]>([]);
  const [apiHealth, setApiHealth] = useState<HealthStatus | null>(null);
  const [detectorHealth, setDetectorHealth] =
    useState<DetectorHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [statsError, setStatsError] = useState<string | null>(null);

  const fetchDashboardData = useCallback(async () => {
    const [statsRes, potholesRes, adminsRes, healthRes, detRes] =
      await Promise.allSettled([
        urbanixApi.getSystemStats(),
        urbanixApi.listPotholes({ limit: 100, include_merged: true }),
        urbanixApi.listAdmins(),
        urbanixApi.getHealth(),
        urbanixApi.getDetectorHealth(),
      ]);

    return { statsRes, potholesRes, adminsRes, healthRes, detRes };
  }, []);

  const applyDashboardResults = useCallback(
    (res: Awaited<ReturnType<typeof fetchDashboardData>>) => {
      const { statsRes, potholesRes, adminsRes, healthRes, detRes } = res;
      if (statsRes.status === "fulfilled") {
        setStats(statsRes.value);
        setStatsError(null);
      } else {
        const err = statsRes.reason;
        setStatsError(
          err instanceof ApiError ? err.detail : "Failed to load system stats"
        );
      }

      if (potholesRes.status === "fulfilled") {
        setPotholes(potholesRes.value);
        setPotholesError(null);
      } else {
        const err = potholesRes.reason;
        setPotholes(null);
        setPotholesError(
          err instanceof ApiError
            ? `GET /api/v1/admin/potholes returned ${err.status}: ${err.detail}`
            : "Could not load pothole list"
        );
      }

      if (adminsRes.status === "fulfilled") {
        setAdmins(adminsRes.value);
      }
      if (healthRes.status === "fulfilled") {
        setApiHealth(healthRes.value);
      }
      if (detRes.status === "fulfilled") {
        setDetectorHealth(detRes.value);
      }
      setLoading(false);
    },
    []
  );

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setStatsError(null);
    setPotholesError(null);
    const res = await fetchDashboardData();
    applyDashboardResults(res);
  }, [fetchDashboardData, applyDashboardResults]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    fetchDashboardData().then((res) => {
      if (!cancelled) applyDashboardResults(res);
    });
    return () => {
      cancelled = true;
    };
  }, [user, fetchDashboardData, applyDashboardResults]);

  const statusBreakdown = useMemo(() => {
    if (!potholes) return [];
    const counts: Record<string, number> = {};
    for (const p of potholes) {
      const key = (p.status || "unknown").toLowerCase();
      counts[key] = (counts[key] || 0) + 1;
    }
    const colorMap: Record<string, string> = {
      active: "#06b6d4",
      verified: "#3b82f6",
      in_progress: "#f59e0b",
      repaired: "#10b981",
      rejected: "#ef4444",
    };
    return Object.entries(counts).map(([status, value]) => ({
      label: status.replace("_", " "),
      value,
      color: colorMap[status] || "#64748b",
    }));
  }, [potholes]);

  const adminRoleBreakdown = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const a of admins) {
      const role = a.role || "admin";
      counts[role] = (counts[role] || 0) + 1;
    }
    const colorMap: Record<string, string> = {
      superadmin: "#8b5cf6",
      admin: "#3b82f6",
      moderator: "#06b6d4",
    };
    return Object.entries(counts).map(([role, value]) => ({
      label: role,
      value,
      color: colorMap[role] || "#64748b",
    }));
  }, [admins]);

  const avgReportsPerPothole = useMemo(() => {
    if (!stats || stats.potholes.active === 0) return "0.0";
    return (stats.reports.total / stats.potholes.active).toFixed(1);
  }, [stats]);

  return (
    <AppShell>
      <div className="space-y-6">
        {/* Page Header */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-100">
              Operations Overview
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Live telemetry, spatial deduplication metrics, and infrastructure
              health from Urbanix API.
            </p>
          </div>
          <button
            type="button"
            onClick={loadDashboard}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-white/[0.08] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            />
            Refresh metrics
          </button>
        </div>

        {statsError && (
          <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{statsError}</span>
          </div>
        )}

        {/* Primary KPI Grid */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="Canonical Potholes"
            value={stats ? stats.potholes.total.toLocaleString() : "—"}
            sublabel={
              stats
                ? `${stats.potholes.active} active · ${stats.potholes.merged} merged`
                : "Total physical entities"
            }
            icon={<MapPin className="h-5 w-5" />}
            accent="cyan"
            loading={loading}
          />
          <StatCard
            label="Observation Reports"
            value={stats ? stats.reports.total.toLocaleString() : "—"}
            sublabel={`~${avgReportsPerPothole} reports / active pothole`}
            icon={<Layers className="h-5 w-5" />}
            accent="blue"
            loading={loading}
          />
          <StatCard
            label="Pairwise Associations"
            value={stats ? stats.associations.total.toLocaleString() : "—"}
            sublabel="Spatial-temporal-visual links"
            icon={<GitMerge className="h-5 w-5" />}
            accent="emerald"
            loading={loading}
          />
          <StatCard
            label="Active Admins"
            value={stats ? stats.admins.active.toLocaleString() : "—"}
            sublabel={`${admins.length} total RBAC records`}
            icon={<Users className="h-5 w-5" />}
            accent="violet"
            loading={loading}
          />
        </div>

        {/* Analytics Charts Row */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader
              title="Pothole Deduplication Ratio"
              subtitle="Active canonical entities vs merged duplicate clusters"
              icon={<GitMerge className="h-4 w-4" />}
            />
            <CardBody>
              {stats ? (
                <DonutChart
                  centerValue={stats.potholes.total.toLocaleString()}
                  centerLabel="Potholes"
                  segments={[
                    {
                      label: "Active canonical",
                      value: stats.potholes.active,
                      color: "#06b6d4",
                    },
                    {
                      label: "Merged duplicates",
                      value: stats.potholes.merged,
                      color: "#10b981",
                    },
                  ]}
                />
              ) : (
                <div className="h-44 animate-pulse rounded-xl bg-white/[0.04]" />
              )}
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title="System Entity Volume"
              subtitle="Live database table distribution from /api/v1/admin/stats"
              icon={<Activity className="h-4 w-4" />}
            />
            <CardBody>
              {stats ? (
                <HorizontalBarChart
                  data={[
                    {
                      label: "Observation Reports",
                      value: stats.reports.total,
                      color: "#3b82f6",
                    },
                    {
                      label: "Pairwise Associations",
                      value: stats.associations.total,
                      color: "#10b981",
                    },
                    {
                      label: "Active Potholes",
                      value: stats.potholes.active,
                      color: "#06b6d4",
                    },
                    {
                      label: "Merged Potholes",
                      value: stats.potholes.merged,
                      color: "#f59e0b",
                    },
                    {
                      label: "Active Administrators",
                      value: stats.admins.active,
                      color: "#8b5cf6",
                    },
                  ]}
                />
              ) : (
                <div className="h-44 animate-pulse rounded-xl bg-white/[0.04]" />
              )}
            </CardBody>
          </Card>
        </div>

        {/* Secondary Insights: Lifecycle Status + Service Health & RBAC */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader
              title="Recent Canonical Potholes"
              subtitle="Latest records returned by /api/v1/admin/potholes"
              icon={<MapPin className="h-4 w-4" />}
              action={
                <Link
                  href="/potholes"
                  className="inline-flex items-center gap-1 text-xs font-medium text-cyan-400 hover:text-cyan-300"
                >
                  Open issue monitor
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              }
            />
            <CardBody>
              {potholesError ? (
                <div className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-4 text-xs text-amber-200 space-y-2">
                  <div className="flex items-center gap-2 font-semibold">
                    <AlertTriangle className="h-4 w-4 text-amber-400" />
                    <span>Pothole listing unavailable from backend</span>
                  </div>
                  <p className="text-amber-200/80 font-mono break-all">
                    {potholesError}
                  </p>
                  <p className="text-slate-300">
                    You can still update any pothole status by UUID on the{" "}
                    <Link
                      href="/potholes"
                      className="text-cyan-400 underline hover:text-cyan-300"
                    >
                      Pothole Issues
                    </Link>{" "}
                    page or inspect geotagged reports in{" "}
                    <Link
                      href="/reports"
                      className="text-cyan-400 underline hover:text-cyan-300"
                    >
                      Reports &amp; Spatial
                    </Link>
                    .
                  </p>
                </div>
              ) : potholes && potholes.length > 0 ? (
                <div className="space-y-4">
                  {statusBreakdown.length > 0 && (
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                      {statusBreakdown.map((item) => (
                        <div
                          key={item.label}
                          className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2"
                        >
                          <p className="text-[11px] capitalize text-slate-400">
                            {item.label}
                          </p>
                          <p className="mt-0.5 font-mono text-base font-semibold text-slate-100">
                            {item.value}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-white/[0.06] text-slate-400">
                          <th className="pb-2.5 font-medium">Pothole ID</th>
                          <th className="pb-2.5 font-medium">Status</th>
                          <th className="pb-2.5 font-medium">Reports</th>
                          <th className="pb-2.5 font-medium">Last Seen</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-white/[0.05]">
                        {potholes.slice(0, 6).map((p) => (
                          <tr key={p.id} className="hover:bg-white/[0.02]">
                            <td className="py-2.5 font-mono text-slate-200">
                              {p.id.slice(0, 12)}…
                            </td>
                            <td className="py-2.5">
                              <Badge tone={statusTone(p.status)} dot>
                                {p.status}
                              </Badge>
                            </td>
                            <td className="py-2.5 font-mono text-slate-300">
                              {p.report_count}
                            </td>
                            <td className="py-2.5 text-slate-400">
                              {formatRelative(p.last_seen_at)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : loading ? (
                <div className="h-40 animate-pulse rounded-xl bg-white/[0.04]" />
              ) : (
                <p className="text-xs text-slate-400">
                  No pothole entities found in the database yet.
                </p>
              )}
            </CardBody>
          </Card>

          {/* Service Health & RBAC Snapshot */}
          <div className="space-y-6">
            <Card>
              <CardHeader
                title="Inference & API Node"
                subtitle="Live service deployment metadata"
                icon={<Cpu className="h-4 w-4" />}
              />
              <CardBody className="space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">Service</span>
                  <span className="font-mono text-slate-200">
                    {apiHealth?.service || "urbanix-backend"}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">API Version</span>
                  <Badge tone={apiHealth ? "emerald" : "neutral"}>
                    {apiHealth ? `v${apiHealth.version}` : "Unavailable"}
                  </Badge>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">YOLO Deployment</span>
                  <span className="font-mono text-slate-200">
                    {detectorHealth?.deployment || "—"}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">Region</span>
                  <span className="text-slate-200">
                    {detectorHealth?.location || "—"}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">Detector Status</span>
                  <Badge
                    tone={
                      detectorHealth
                        ? statusTone(detectorHealth.status)
                        : "neutral"
                    }
                    dot
                  >
                    {detectorHealth?.status || "Checking"}
                  </Badge>
                </div>
              </CardBody>
            </Card>

            <Card>
              <CardHeader
                title="RBAC Role Distribution"
                subtitle="Registered internal admin accounts"
                icon={<Shield className="h-4 w-4" />}
                action={
                  <Link
                    href="/admins"
                    className="text-xs font-medium text-cyan-400 hover:text-cyan-300"
                  >
                    Manage
                  </Link>
                }
              />
              <CardBody>
                {adminRoleBreakdown.length > 0 ? (
                  <HorizontalBarChart data={adminRoleBreakdown} />
                ) : (
                  <p className="text-xs text-slate-400">
                    No admin records returned.
                  </p>
                )}
              </CardBody>
            </Card>
          </div>
        </div>

        {/* Quick Navigation */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <Link
            href="/reports"
            className="group rounded-xl border border-white/[0.08] bg-[#0f1624]/80 p-4 transition hover:border-cyan-500/35 hover:bg-[#131c2e]"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <FileSearch className="h-4 w-4 text-cyan-400" />
                <span className="text-sm font-semibold text-slate-100">
                  Spatial Reports &amp; Association
                </span>
              </div>
              <ArrowRight className="h-4 w-4 text-slate-500 transition group-hover:translate-x-0.5 group-hover:text-cyan-400" />
            </div>
            <p className="mt-2 text-xs text-slate-400">
              Query nearby PostGIS observations, upload images, and run
              duplicate association.
            </p>
          </Link>

          <Link
            href="/pipeline"
            className="group rounded-xl border border-white/[0.08] bg-[#0f1624]/80 p-4 transition hover:border-cyan-500/35 hover:bg-[#131c2e]"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <Sparkles className="h-4 w-4 text-emerald-400" />
                <span className="text-sm font-semibold text-slate-100">
                  Live Detection Pipeline
                </span>
              </div>
              <ArrowRight className="h-4 w-4 text-slate-500 transition group-hover:translate-x-0.5 group-hover:text-emerald-400" />
            </div>
            <p className="mt-2 text-xs text-slate-400">
              Stream NDJSON pipeline telemetry, inspect bounding boxes, and
              create geotagged reports.
            </p>
          </Link>

          <Link
            href="/admins"
            className="group rounded-xl border border-white/[0.08] bg-[#0f1624]/80 p-4 transition hover:border-cyan-500/35 hover:bg-[#131c2e]"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <Shield className="h-4 w-4 text-violet-400" />
                <span className="text-sm font-semibold text-slate-100">
                  Admin Users &amp; Permissions
                </span>
              </div>
              <ArrowRight className="h-4 w-4 text-slate-500 transition group-hover:translate-x-0.5 group-hover:text-violet-400" />
            </div>
            <p className="mt-2 text-xs text-slate-400">
              Provision, toggle, update roles, and revoke administrative access.
            </p>
          </Link>
        </div>
      </div>
    </AppShell>
  );
}

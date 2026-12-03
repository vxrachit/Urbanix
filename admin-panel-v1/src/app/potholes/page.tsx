"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpDown,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Filter,
  MapPin,
  RefreshCw,
  Search,
  Wrench,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { AdminPothole, PotholeStatus } from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Modal } from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

const POTHOLE_STATUSES: PotholeStatus[] = [
  "active",
  "verified",
  "in_progress",
  "repaired",
  "rejected",
];

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export default function PotholesPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [potholes, setPotholes] = useState<AdminPothole[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Backend query params
  const [skip, setSkip] = useState(0);
  const [limit, setLimit] = useState(50);
  const [includeMerged, setIncludeMerged] = useState(false);

  // Client filters & sort
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<"last_seen_at" | "report_count" | "detection_count">(
    "last_seen_at"
  );
  const [sortAsc, setSortAsc] = useState(false);

  // Inline / modal status update
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [manualOpen, setManualOpen] = useState(false);
  const [manualId, setManualId] = useState("");
  const [manualStatus, setManualStatus] = useState<PotholeStatus>("verified");
  const [manualSubmitting, setManualSubmitting] = useState(false);

  const loadPotholes = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await urbanixApi.listPotholes({
        skip,
        limit,
        include_merged: includeMerged,
      });
      setPotholes(data);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? `HTTP ${err.status}: ${err.detail}`
          : "Failed to load potholes";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [skip, limit, includeMerged]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    urbanixApi
      .listPotholes({
        skip,
        limit,
        include_merged: includeMerged,
      })
      .then((data) => {
        if (!cancelled) {
          setPotholes(data);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof ApiError
              ? `HTTP ${err.status}: ${err.detail}`
              : "Failed to load potholes"
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [user, skip, limit, includeMerged]);

  const filteredPotholes = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = potholes.filter((p) => {
      if (
        statusFilter !== "all" &&
        (p.status || "").toLowerCase() !== statusFilter
      ) {
        return false;
      }
      if (!q) return true;
      return (
        p.id.toLowerCase().includes(q) ||
        (p.merged_into_id || "").toLowerCase().includes(q) ||
        (p.status || "").toLowerCase().includes(q)
      );
    });

    return [...list].sort((a, b) => {
      let cmp = 0;
      if (sortBy === "report_count") {
        cmp = (a.report_count || 0) - (b.report_count || 0);
      } else if (sortBy === "detection_count") {
        cmp = (a.detection_count || 0) - (b.detection_count || 0);
      } else {
        const ta = a.last_seen_at ? new Date(a.last_seen_at).getTime() : 0;
        const tb = b.last_seen_at ? new Date(b.last_seen_at).getTime() : 0;
        cmp = ta - tb;
      }
      return sortAsc ? cmp : -cmp;
    });
  }, [potholes, search, statusFilter, sortBy, sortAsc]);

  async function handleStatusChange(potholeId: string, newStatus: string) {
    setUpdatingId(potholeId);
    try {
      const res = await urbanixApi.updatePotholeStatus(potholeId, newStatus);
      setPotholes((prev) =>
        prev.map((item) =>
          item.id === potholeId ? { ...item, status: res.status } : item
        )
      );
      pushToast({
        type: "success",
        title: "Pothole status updated",
        description: res.message,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Status update failed",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setUpdatingId(null);
    }
  }

  async function handleManualSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleanId = manualId.trim();
    if (!cleanId) return;
    setManualSubmitting(true);
    try {
      const res = await urbanixApi.updatePotholeStatus(cleanId, manualStatus);
      pushToast({
        type: "success",
        title: "Pothole updated",
        description: res.message,
      });
      setManualOpen(false);
      setManualId("");
      loadPotholes();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Update failed",
        description: err instanceof ApiError ? err.detail : "Invalid UUID or request failed",
      });
    } finally {
      setManualSubmitting(false);
    }
  }

  function toggleSort(field: "last_seen_at" | "report_count" | "detection_count") {
    if (sortBy === field) {
      setSortAsc((prev) => !prev);
    } else {
      setSortBy(field);
      setSortAsc(false);
    }
  }

  async function copyUuid(value: string) {
    await navigator.clipboard.writeText(value);
    pushToast({ type: "info", title: "Copied UUID", description: value });
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-100">
              Pothole Issue Monitoring
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Inspect canonical pothole entities, merge provenance, and manage
              remediation lifecycle states.
            </p>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setManualOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl border border-cyan-500/30 bg-cyan-500/10 px-3.5 py-2 text-xs font-semibold text-cyan-300 transition hover:bg-cyan-500/20"
            >
              <Wrench className="h-3.5 w-3.5" />
              Update by UUID
            </button>
            <button
              type="button"
              onClick={loadPotholes}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-white/[0.08] disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
              Refresh
            </button>
          </div>
        </div>

        {/* Filter Bar */}
        <Card>
          <CardBody className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="relative flex-1 max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter by pothole UUID or merged_into_id..."
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2 pl-9 pr-3.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-1.5 text-xs text-slate-400">
                <Filter className="h-3.5 w-3.5" />
                <span>Status:</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {["all", ...POTHOLE_STATUSES].map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setStatusFilter(st)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium capitalize transition ${
                      statusFilter === st
                        ? "bg-cyan-500/20 text-cyan-300 border border-cyan-500/35"
                        : "bg-white/[0.04] text-slate-400 border border-white/[0.06] hover:text-slate-200"
                    }`}
                  >
                    {st.replace("_", " ")}
                  </button>
                ))}
              </div>

              <label className="ml-1 flex cursor-pointer items-center gap-2 rounded-lg border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={includeMerged}
                  onChange={(e) => {
                    setSkip(0);
                    setIncludeMerged(e.target.checked);
                  }}
                  className="rounded border-slate-600 bg-slate-900 text-cyan-500 focus:ring-cyan-500"
                />
                Include merged
              </label>
            </div>
          </CardBody>
        </Card>

        {error && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200 space-y-1.5">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              <span>Backend error loading /api/v1/admin/potholes</span>
            </div>
            <p className="font-mono break-all text-amber-200/80">{error}</p>
            <p className="text-slate-300">
              You can still update any pothole status directly using the{" "}
              <button
                type="button"
                onClick={() => setManualOpen(true)}
                className="text-cyan-400 underline hover:text-cyan-300"
              >
                Update by UUID
              </button>{" "}
              action (<code className="text-slate-200">PATCH /api/v1/admin/potholes/&#123;id&#125;</code>).
            </p>
          </div>
        )}

        {/* Table Card */}
        <Card>
          <CardHeader
            title={`Canonical Issues (${filteredPotholes.length})`}
            subtitle={`Showing offset ${skip} · limit ${limit}`}
            icon={<MapPin className="h-4 w-4" />}
            action={
              <div className="flex items-center gap-2">
                <select
                  value={limit}
                  onChange={(e) => {
                    setSkip(0);
                    setLimit(Number(e.target.value));
                  }}
                  className="rounded-lg border border-white/[0.1] bg-[#090d16] px-2.5 py-1 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                >
                  <option value={25}>25 / page</option>
                  <option value={50}>50 / page</option>
                  <option value={100}>100 / page</option>
                  <option value={200}>200 / page</option>
                </select>
              </div>
            }
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.07] bg-white/[0.02] text-slate-400">
                  <th className="px-5 py-3 font-medium">Pothole ID</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">
                    <button
                      type="button"
                      onClick={() => toggleSort("report_count")}
                      className="inline-flex items-center gap-1 hover:text-slate-200"
                    >
                      Reports
                      <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3 font-medium">
                    <button
                      type="button"
                      onClick={() => toggleSort("detection_count")}
                      className="inline-flex items-center gap-1 hover:text-slate-200"
                    >
                      Detections
                      <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3 font-medium">First Detected</th>
                  <th className="px-4 py-3 font-medium">
                    <button
                      type="button"
                      onClick={() => toggleSort("last_seen_at")}
                      className="inline-flex items-center gap-1 hover:text-slate-200"
                    >
                      Last Seen
                      <ArrowUpDown className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3 font-medium">Merged Into</th>
                  <th className="px-5 py-3 text-right font-medium">
                    Update Lifecycle
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {loading ? (
                  Array.from({ length: 5 }).map((_, idx) => (
                    <tr key={idx}>
                      <td colSpan={8} className="px-5 py-3.5">
                        <div className="h-5 animate-pulse rounded bg-white/[0.05]" />
                      </td>
                    </tr>
                  ))
                ) : filteredPotholes.length === 0 ? (
                  <tr>
                    <td
                      colSpan={8}
                      className="px-5 py-10 text-center text-slate-400"
                    >
                      No potholes match the current filters.
                    </td>
                  </tr>
                ) : (
                  filteredPotholes.map((p) => (
                    <tr
                      key={p.id}
                      className="transition hover:bg-white/[0.02]"
                    >
                      <td className="px-5 py-3.5 font-mono text-slate-200">
                        <div className="flex items-center gap-1.5">
                          <span title={p.id}>{p.id.slice(0, 14)}…</span>
                          <button
                            type="button"
                            onClick={() => copyUuid(p.id)}
                            className="rounded p-1 text-slate-500 hover:bg-white/[0.06] hover:text-slate-200"
                            title="Copy full UUID"
                          >
                            <Copy className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <Badge tone={statusTone(p.status)} dot>
                          {p.status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-200">
                        {p.report_count}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-300">
                        {p.detection_count ?? "—"}
                      </td>
                      <td className="px-4 py-3.5 text-slate-400 whitespace-nowrap">
                        {formatDate(p.first_detected_at)}
                      </td>
                      <td className="px-4 py-3.5 text-slate-300 whitespace-nowrap">
                        {formatDate(p.last_seen_at)}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-400">
                        {p.merged_into_id ? (
                          <span title={p.merged_into_id}>
                            {p.merged_into_id.slice(0, 10)}…
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <select
                          aria-label={`Change status for ${p.id}`}
                          value={p.status}
                          disabled={updatingId === p.id}
                          onChange={(e) =>
                            handleStatusChange(p.id, e.target.value)
                          }
                          className="rounded-lg border border-white/[0.1] bg-[#090d16] px-2.5 py-1.5 text-xs font-medium text-slate-200 focus:border-cyan-500 focus:outline-none disabled:opacity-50"
                        >
                          {POTHOLE_STATUSES.map((st) => (
                            <option key={st} value={st}>
                              {st}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Pagination */}
          <div className="flex items-center justify-between border-t border-white/[0.06] px-5 py-3.5 text-xs text-slate-400">
            <span>
              Offset <span className="font-mono text-slate-200">{skip}</span> ·
              Returned{" "}
              <span className="font-mono text-slate-200">
                {potholes.length}
              </span>
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={skip === 0 || loading}
                onClick={() => setSkip((s) => Math.max(0, s - limit))}
                className="inline-flex items-center gap-1 rounded-lg border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-slate-200 hover:bg-white/[0.07] disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={potholes.length < limit || loading}
                onClick={() => setSkip((s) => s + limit)}
                className="inline-flex items-center gap-1 rounded-lg border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-slate-200 hover:bg-white/[0.07] disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </Card>
      </div>

      {/* Manual Status Update Modal */}
      <Modal
        open={manualOpen}
        onClose={() => setManualOpen(false)}
        title="Update Pothole Status by UUID"
        subtitle="Calls PATCH /api/v1/admin/potholes/{pothole_id}"
      >
        <form onSubmit={handleManualSubmit} className="space-y-4">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Pothole UUID
            </label>
            <input
              type="text"
              required
              value={manualId}
              onChange={(e) => setManualId(e.target.value)}
              placeholder="3fa85f64-5717-4562-b3fc-2c963f66afa6"
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3.5 py-2.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Operational Status
            </label>
            <select
              value={manualStatus}
              onChange={(e) => setManualStatus(e.target.value as PotholeStatus)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3.5 py-2.5 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              {POTHOLE_STATUSES.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setManualOpen(false)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-xs font-medium text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={manualSubmitting}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5" />
              {manualSubmitting ? "Updating..." : "Update Status"}
            </button>
          </div>
        </form>
      </Modal>
    </AppShell>
  );
}

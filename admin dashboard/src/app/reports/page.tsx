"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Compass,
  Copy,
  Eye,
  FileSearch,
  GitMerge,
  ImagePlus,
  LocateFixed,
  Plus,
  RefreshCw,
  Search,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type {
  ReportAssociationResponse,
  ReportItem,
} from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { HorizontalBarChart } from "@/components/ui/Charts";
import { Modal } from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

const LOCATION_PRESETS = [
  { label: "New Delhi", lat: 28.7041, lon: 77.1025 },
  { label: "Bengaluru", lat: 12.9716, lon: 77.5946 },
  { label: "Mumbai", lat: 19.076, lon: 72.8777 },
];

export default function ReportsPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [tab, setTab] = useState<"nearby" | "mine">("nearby");

  // Nearby Spatial Query state
  const [latitude, setLatitude] = useState("28.7041");
  const [longitude, setLongitude] = useState("77.1025");
  const [radiusMeters, setRadiusMeters] = useState("2500");
  const [limit, setLimit] = useState("50");
  const [nearbyResults, setNearbyResults] = useState<ReportItem[]>([]);
  const [nearbyLoading, setNearbyLoading] = useState(false);

  // My reports state
  const [myReports, setMyReports] = useState<ReportItem[]>([]);
  const [myTotal, setMyTotal] = useState(0);
  const [mySkip, setMySkip] = useState(0);
  const [myLoading, setMyLoading] = useState(false);

  // Client filters on active view
  const [search, setSearch] = useState("");
  const [linkFilter, setLinkFilter] = useState<"all" | "linked" | "unlinked">("all");
  const [minConfidence, setMinConfidence] = useState(0);

  // Modals
  const [inspectReport, setInspectReport] = useState<ReportItem | null>(null);
  const [assocResult, setAssocResult] = useState<ReportAssociationResponse | null>(
    null
  );
  const [associatingId, setAssociatingId] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [createObservedAt, setCreateObservedAt] = useState(() =>
    new Date().toISOString()
  );
  const [createLat, setCreateLat] = useState("28.7041");
  const [createLon, setCreateLon] = useState("77.1025");
  const [createHeading, setCreateHeading] = useState("180");
  const [createConf, setCreateConf] = useState("0.91");
  const [createModel, setCreateModel] = useState("urbanix-yolov8s");
  const [createSubmitting, setCreateSubmitting] = useState(false);

  const [uploadTarget, setUploadTarget] = useState<ReportItem | null>(null);
  const [origFile, setOrigFile] = useState<File | null>(null);
  const [cropFile, setCropFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

  const runNearbySearch = useCallback(async () => {
    const lat = Number(latitude);
    const lon = Number(longitude);
    const rad = Number(radiusMeters);
    const lim = Number(limit);
    if (Number.isNaN(lat) || Number.isNaN(lon)) {
      pushToast({
        type: "error",
        title: "Invalid coordinates",
        description: "Latitude and longitude must be valid numbers.",
      });
      return;
    }
    setNearbyLoading(true);
    try {
      const res = await urbanixApi.getNearbyReports({
        latitude: lat,
        longitude: lon,
        radius_meters: Math.min(5000, Math.max(1, rad || 50)),
        limit: Math.min(100, Math.max(1, lim || 50)),
      });
      setNearbyResults(res.results);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Nearby search failed",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setNearbyLoading(false);
    }
  }, [latitude, longitude, radiusMeters, limit, pushToast]);

  const loadMyReports = useCallback(async () => {
    setMyLoading(true);
    try {
      const res = await urbanixApi.getMyReports({ skip: mySkip, limit: 25 });
      setMyReports(res.results);
      setMyTotal(res.total);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to load submission history",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setMyLoading(false);
    }
  }, [mySkip, pushToast]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    urbanixApi
      .getNearbyReports({
        latitude: 28.7041,
        longitude: 77.1025,
        radius_meters: 2500,
        limit: 50,
      })
      .then((res) => {
        if (!cancelled) setNearbyResults(res.results);
      })
      .catch(() => {
        // user can trigger manual search
      });
    urbanixApi
      .getMyReports({ skip: mySkip, limit: 25 })
      .then((res) => {
        if (!cancelled) {
          setMyReports(res.results);
          setMyTotal(res.total);
        }
      })
      .catch(() => {
        // ignore initial load error
      });
    return () => {
      cancelled = true;
    };
  }, [user, mySkip]);

  const activeRows = tab === "nearby" ? nearbyResults : myReports;

  const filteredRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return activeRows.filter((r) => {
      if (linkFilter === "linked" && !r.pothole_id) return false;
      if (linkFilter === "unlinked" && r.pothole_id) return false;
      if (
        minConfidence > 0 &&
        (r.detection_confidence ?? 0) < minConfidence
      ) {
        return false;
      }
      if (!q) return true;
      return (
        r.id.toLowerCase().includes(q) ||
        (r.pothole_id || "").toLowerCase().includes(q) ||
        (r.model_version || "").toLowerCase().includes(q)
      );
    });
  }, [activeRows, search, linkFilter, minConfidence]);

  const confidenceHistogram = useMemo(() => {
    const buckets = {
      high: 0, // >= 0.8
      medium: 0, // 0.5 - 0.79
      low: 0, // < 0.5
      unknown: 0,
    };
    for (const r of activeRows) {
      if (r.detection_confidence === null || r.detection_confidence === undefined) {
        buckets.unknown++;
      } else if (r.detection_confidence >= 0.8) {
        buckets.high++;
      } else if (r.detection_confidence >= 0.5) {
        buckets.medium++;
      } else {
        buckets.low++;
      }
    }
    return [
      { label: "High (>= 80%)", value: buckets.high, color: "#10b981" },
      { label: "Medium (50-79%)", value: buckets.medium, color: "#f59e0b" },
      { label: "Low (< 50%)", value: buckets.low, color: "#ef4444" },
      { label: "Unspecified", value: buckets.unknown, color: "#64748b" },
    ];
  }, [activeRows]);

  async function handleAssociate(reportId: string) {
    setAssociatingId(reportId);
    try {
      const res = await urbanixApi.associateReport(reportId);
      setAssocResult(res);
      pushToast({
        type: "success",
        title: "Association evaluated",
        description: `Action: ${res.cluster_action || "done"} (${res.qualifying_candidates_count}/${res.evaluated_candidates_count} qualifying)`,
      });
      if (tab === "nearby") runNearbySearch();
      else loadMyReports();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Association failed",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setAssociatingId(null);
    }
  }

  async function handleCreateReport(e: React.FormEvent) {
    e.preventDefault();
    setCreateSubmitting(true);
    try {
      const lat = createLat.trim() ? Number(createLat) : null;
      const lon = createLon.trim() ? Number(createLon) : null;
      const created = await urbanixApi.createReport({
        observed_at: createObservedAt.trim(),
        latitude: lat,
        longitude: lon,
        heading_degrees: createHeading.trim() ? Number(createHeading) : null,
        detection_confidence: createConf.trim() ? Number(createConf) : null,
        model_version: createModel.trim() || null,
      });
      pushToast({
        type: "success",
        title: "Report created",
        description: `Report ${created.id}`,
      });
      setCreateOpen(false);
      if (lat !== null && lon !== null) {
        setLatitude(String(lat));
        setLongitude(String(lon));
      }
      loadMyReports();
      runNearbySearch();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Report creation failed",
        description: err instanceof ApiError ? err.detail : "Validation failed",
      });
    } finally {
      setCreateSubmitting(false);
    }
  }

  async function handleUploadImages(e: React.FormEvent) {
    e.preventDefault();
    if (!uploadTarget || !origFile || !cropFile) return;
    setUploading(true);
    try {
      await urbanixApi.uploadReportImages(uploadTarget.id, origFile, cropFile);
      pushToast({
        type: "success",
        title: "Images uploaded",
        description: `Attached original and cropped images to ${uploadTarget.id.slice(0, 8)}…`,
      });
      setUploadTarget(null);
      setOrigFile(null);
      setCropFile(null);
      if (tab === "nearby") runNearbySearch();
      else loadMyReports();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Image upload failed",
        description: err instanceof ApiError ? err.detail : "Upload failed",
      });
    } finally {
      setUploading(false);
    }
  }

  function useBrowserGps() {
    if (!navigator.geolocation) {
      pushToast({
        type: "error",
        title: "Geolocation unavailable",
        description: "Browser does not support Geolocation API.",
      });
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitude(pos.coords.latitude.toFixed(6));
        setLongitude(pos.coords.longitude.toFixed(6));
      },
      (err) => {
        pushToast({
          type: "error",
          title: "GPS error",
          description: err.message,
        });
      }
    );
  }

  return (
    <AppShell>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-100">
              Reports &amp; Spatial Explorer
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Query PostGIS observation records, upload evidence images, and run
              duplicate pothole association.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setCreateObservedAt(new Date().toISOString());
              setCreateOpen(true);
            }}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:brightness-110"
          >
            <Plus className="h-4 w-4" />
            Create Report
          </button>
        </div>

        {/* Mode Switcher */}
        <div className="inline-flex rounded-xl border border-white/[0.08] bg-[#0f1624] p-1">
          <button
            type="button"
            onClick={() => setTab("nearby")}
            className={`rounded-lg px-4 py-2 text-xs font-medium transition ${
              tab === "nearby"
                ? "bg-cyan-500/15 text-cyan-300 border border-cyan-500/30"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Nearby Spatial Search ({nearbyResults.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("mine")}
            className={`rounded-lg px-4 py-2 text-xs font-medium transition ${
              tab === "mine"
                ? "bg-cyan-500/15 text-cyan-300 border border-cyan-500/30"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            My Submissions ({myTotal})
          </button>
        </div>

        {/* Spatial Controls + Confidence Chart */}
        {tab === "nearby" && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader
                title="PostGIS Geodesic Search"
                subtitle="Calls GET /api/v1/reports/nearby using ST_DWithin (WGS 84)"
                icon={<Compass className="h-4 w-4" />}
                action={
                  <button
                    type="button"
                    onClick={useBrowserGps}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2.5 py-1 text-xs text-slate-200 hover:bg-white/[0.08]"
                  >
                    <LocateFixed className="h-3.5 w-3.5 text-cyan-400" />
                    My GPS
                  </button>
                }
              />
              <CardBody className="space-y-4">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Latitude
                    </label>
                    <input
                      type="number"
                      step="any"
                      value={latitude}
                      onChange={(e) => setLatitude(e.target.value)}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Longitude
                    </label>
                    <input
                      type="number"
                      step="any"
                      value={longitude}
                      onChange={(e) => setLongitude(e.target.value)}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Radius (m, max 5000)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={5000}
                      value={radiusMeters}
                      onChange={(e) => setRadiusMeters(e.target.value)}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Limit (max 100)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={limit}
                      onChange={(e) => setLimit(e.target.value)}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="text-slate-500">Presets:</span>
                    {LOCATION_PRESETS.map((preset) => (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => {
                          setLatitude(String(preset.lat));
                          setLongitude(String(preset.lon));
                        }}
                        className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-slate-300 hover:border-cyan-500/30 hover:text-cyan-300"
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={runNearbySearch}
                    disabled={nearbyLoading}
                    className="inline-flex items-center gap-2 rounded-xl bg-cyan-500/20 border border-cyan-500/35 px-4 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/30 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${
                        nearbyLoading ? "animate-spin" : ""
                      }`}
                    />
                    Search Radius
                  </button>
                </div>
              </CardBody>
            </Card>

            <Card>
              <CardHeader
                title="Confidence Distribution"
                subtitle="Across loaded report observations"
              />
              <CardBody>
                <HorizontalBarChart data={confidenceHistogram} />
              </CardBody>
            </Card>
          </div>
        )}

        {/* Filter Bar */}
        <Card>
          <CardBody className="flex flex-wrap items-center justify-between gap-4">
            <div className="relative flex-1 min-w-[220px] max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search report ID, pothole ID, or model..."
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2 pl-9 pr-3.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs">
              <div className="flex gap-1.5">
                {(["all", "linked", "unlinked"] as const).map((f) => (
                  <button
                    key={f}
                    type="button"
                    onClick={() => setLinkFilter(f)}
                    className={`rounded-lg px-2.5 py-1 capitalize transition ${
                      linkFilter === f
                        ? "bg-cyan-500/20 text-cyan-300 border border-cyan-500/35"
                        : "bg-white/[0.04] text-slate-400 border border-white/[0.06] hover:text-slate-200"
                    }`}
                  >
                    {f}
                  </button>
                ))}
              </div>

              <label className="flex items-center gap-2 text-slate-400">
                <span>Min conf: {(minConfidence * 100).toFixed(0)}%</span>
                <input
                  type="range"
                  min={0}
                  max={0.95}
                  step={0.05}
                  value={minConfidence}
                  onChange={(e) => setMinConfidence(Number(e.target.value))}
                  className="w-24 accent-cyan-500"
                />
              </label>
            </div>
          </CardBody>
        </Card>

        {/* Reports Table */}
        <Card>
          <CardHeader
            title={`Observation Reports (${filteredRows.length})`}
            subtitle={
              tab === "nearby"
                ? `Sorted by distance from (${latitude}, ${longitude})`
                : `Your submitted reports (total ${myTotal})`
            }
            icon={<FileSearch className="h-4 w-4" />}
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.07] bg-white/[0.02] text-slate-400">
                  <th className="px-5 py-3 font-medium">Report ID</th>
                  <th className="px-4 py-3 font-medium">Pothole Link</th>
                  <th className="px-4 py-3 font-medium">Coordinates</th>
                  {tab === "nearby" && (
                    <th className="px-4 py-3 font-medium">Distance</th>
                  )}
                  <th className="px-4 py-3 font-medium">Confidence</th>
                  <th className="px-4 py-3 font-medium">Model</th>
                  <th className="px-4 py-3 font-medium">Observed At</th>
                  <th className="px-5 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {(tab === "nearby" ? nearbyLoading : myLoading) ? (
                  Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i}>
                      <td colSpan={8} className="px-5 py-3.5">
                        <div className="h-5 animate-pulse rounded bg-white/[0.05]" />
                      </td>
                    </tr>
                  ))
                ) : filteredRows.length === 0 ? (
                  <tr>
                    <td
                      colSpan={8}
                      className="px-5 py-10 text-center text-slate-400"
                    >
                      No reports found matching the current search parameters.
                    </td>
                  </tr>
                ) : (
                  filteredRows.map((r) => (
                    <tr key={r.id} className="hover:bg-white/[0.02]">
                      <td className="px-5 py-3.5 font-mono text-slate-200">
                        <div className="flex items-center gap-1.5">
                          <span title={r.id}>{r.id.slice(0, 10)}…</span>
                          <button
                            type="button"
                            onClick={async () => {
                              await navigator.clipboard.writeText(r.id);
                              pushToast({
                                type: "info",
                                title: "Copied Report ID",
                                description: r.id,
                              });
                            }}
                            className="rounded p-1 text-slate-500 hover:bg-white/[0.06] hover:text-slate-200"
                            title="Copy UUID"
                          >
                            <Copy className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        {r.pothole_id ? (
                          <div className="flex items-center gap-1.5">
                            <Badge tone="emerald" dot>
                              {r.pothole_status || "linked"}
                            </Badge>
                            <span
                              className="font-mono text-[11px] text-slate-400"
                              title={r.pothole_id}
                            >
                              {r.pothole_id.slice(0, 8)}…
                            </span>
                          </div>
                        ) : (
                          <Badge tone="neutral">unlinked</Badge>
                        )}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-300 whitespace-nowrap">
                        {r.latitude !== null && r.longitude !== null
                          ? `${r.latitude.toFixed(5)}, ${r.longitude.toFixed(5)}`
                          : "—"}
                      </td>
                      {tab === "nearby" && (
                        <td className="px-4 py-3.5 font-mono text-cyan-300">
                          {r.distance_meters !== undefined
                            ? `${r.distance_meters.toFixed(2)} m`
                            : "—"}
                        </td>
                      )}
                      <td className="px-4 py-3.5 font-mono">
                        {r.detection_confidence !== null &&
                        r.detection_confidence !== undefined ? (
                          <Badge
                            tone={
                              r.detection_confidence >= 0.8
                                ? "emerald"
                                : r.detection_confidence >= 0.5
                                ? "amber"
                                : "rose"
                            }
                          >
                            {(r.detection_confidence * 100).toFixed(1)}%
                          </Badge>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-400">
                        {r.model_version || "—"}
                      </td>
                      <td className="px-4 py-3.5 text-slate-400 whitespace-nowrap">
                        {new Date(r.observed_at).toLocaleString()}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setInspectReport(r)}
                            className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-1.5 text-slate-300 hover:bg-white/[0.08]"
                            title="Inspect full record"
                          >
                            <Eye className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setUploadTarget(r)}
                            className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-1.5 text-slate-300 hover:bg-white/[0.08]"
                            title="Upload original & cropped images"
                          >
                            <ImagePlus className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={associatingId === r.id}
                            onClick={() => handleAssociate(r.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-50"
                            title="Evaluate & associate duplicates"
                          >
                            <GitMerge className="h-3 w-3" />
                            {associatingId === r.id ? "Running..." : "Associate"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {tab === "mine" && myTotal > 25 && (
            <div className="flex items-center justify-between border-t border-white/[0.06] px-5 py-3 text-xs text-slate-400">
              <span>
                Showing {mySkip + 1}–{Math.min(myTotal, mySkip + 25)} of{" "}
                {myTotal}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={mySkip === 0}
                  onClick={() => setMySkip((s) => Math.max(0, s - 25))}
                  className="rounded-lg border border-white/[0.08] px-3 py-1 text-slate-200 disabled:opacity-40"
                >
                  Prev
                </button>
                <button
                  type="button"
                  disabled={mySkip + 25 >= myTotal}
                  onClick={() => setMySkip((s) => s + 25)}
                  className="rounded-lg border border-white/[0.08] px-3 py-1 text-slate-200 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </Card>
      </div>

      {/* Report Detail Modal */}
      <Modal
        open={Boolean(inspectReport)}
        onClose={() => setInspectReport(null)}
        title="Observation Report Details"
        subtitle={inspectReport?.id}
        maxWidthClass="max-w-2xl"
      >
        {inspectReport && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Pothole ID</p>
                <p className="mt-1 font-mono text-slate-100 break-all">
                  {inspectReport.pothole_id || "Unassigned"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Confidence</p>
                <p className="mt-1 font-mono text-slate-100">
                  {inspectReport.detection_confidence !== null
                    ? `${(inspectReport.detection_confidence * 100).toFixed(2)}%`
                    : "—"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Heading</p>
                <p className="mt-1 font-mono text-slate-100">
                  {inspectReport.heading_degrees !== null
                    ? `${inspectReport.heading_degrees}°`
                    : "—"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Coordinates</p>
                <p className="mt-1 font-mono text-slate-100">
                  {inspectReport.latitude !== null &&
                  inspectReport.longitude !== null
                    ? `${inspectReport.latitude}, ${inspectReport.longitude}`
                    : "—"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Model Version</p>
                <p className="mt-1 font-mono text-slate-100">
                  {inspectReport.model_version || "—"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Detection Index</p>
                <p className="mt-1 font-mono text-slate-100">
                  {inspectReport.detection_index ?? "—"}
                </p>
              </div>
            </div>

            <div className="rounded-xl border border-white/[0.06] bg-[#090d16] p-3.5 space-y-1.5">
              <p className="font-semibold text-slate-300">Storage Paths</p>
              <p className="font-mono text-slate-400 break-all">
                Original: {inspectReport.image_url || "None"}
              </p>
              <p className="font-mono text-slate-400 break-all">
                Crop: {inspectReport.crop_url || "None"}
              </p>
            </div>

            <div className="rounded-xl border border-white/[0.06] bg-[#090d16] p-3.5">
              <p className="mb-1.5 font-semibold text-slate-300">
                Bounding Box JSON
              </p>
              <pre className="font-mono text-[11px] text-cyan-200 overflow-x-auto">
                {JSON.stringify(inspectReport.bounding_box, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </Modal>

      {/* Association Evaluation Result Modal */}
      <Modal
        open={Boolean(assocResult)}
        onClose={() => setAssocResult(null)}
        title="Association Engine Result"
        subtitle={`Source report ${assocResult?.source_report_id || ""}`}
        maxWidthClass="max-w-3xl"
      >
        {assocResult && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Cluster Action</p>
                <p className="mt-1 font-mono font-semibold text-cyan-300">
                  {assocResult.cluster_action || "—"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Canonical Pothole</p>
                <p className="mt-1 font-mono text-slate-100 truncate" title={assocResult.canonical_pothole_id || ""}>
                  {assocResult.canonical_pothole_id || "Unassigned"}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Evaluated</p>
                <p className="mt-1 font-mono text-lg font-bold text-slate-100">
                  {assocResult.evaluated_candidates_count}
                </p>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <p className="text-slate-400">Qualifying</p>
                <p className="mt-1 font-mono text-lg font-bold text-emerald-400">
                  {assocResult.qualifying_candidates_count}
                </p>
              </div>
            </div>

            {assocResult.candidates.length === 0 ? (
              <p className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-4 text-slate-400">
                No nearby candidate reports fell within the configured spatial
                and temporal window.
              </p>
            ) : (
              <div className="space-y-2.5">
                {assocResult.candidates.map((c) => (
                  <div
                    key={c.candidate_report_id}
                    className="rounded-xl border border-white/[0.08] bg-[#090d16] p-3.5 space-y-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono text-slate-200">
                        Candidate: {c.candidate_report_id}
                      </span>
                      <div className="flex items-center gap-2">
                        <Badge tone={statusTone(c.decision)}>{c.decision}</Badge>
                        <Badge tone={statusTone(c.persistence_status)}>
                          {c.persistence_status}
                        </Badge>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 font-mono text-[11px] text-slate-300">
                      <div>Score: {(c.association_score * 100).toFixed(1)}%</div>
                      <div>Dist: {c.distance_meters.toFixed(2)}m</div>
                      <div>Δt: {c.time_delta_seconds.toFixed(1)}s</div>
                      <div>
                        Visual:{" "}
                        {c.visual_similarity !== null
                          ? `${(c.visual_similarity * 100).toFixed(1)}%`
                          : "—"}
                      </div>
                      <div>
                        Heading:{" "}
                        {c.heading_delta_degrees !== null
                          ? `${c.heading_delta_degrees.toFixed(1)}°`
                          : "—"}
                      </div>
                    </div>
                    {c.decision_reason && (
                      <p className="text-[11px] text-slate-400">
                        Reason: <span className="font-mono text-slate-300">{c.decision_reason}</span>
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Create Report Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Observation Report"
        subtitle="Submits directly to POST /api/v1/reports"
      >
        <form onSubmit={handleCreateReport} className="space-y-3.5 text-xs">
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Observed At (ISO-8601 UTC)
            </label>
            <input
              type="text"
              required
              value={createObservedAt}
              onChange={(e) => setCreateObservedAt(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-slate-300">
                Latitude
              </label>
              <input
                type="number"
                step="any"
                value={createLat}
                onChange={(e) => setCreateLat(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-300">
                Longitude
              </label>
              <input
                type="number"
                step="any"
                value={createLon}
                onChange={(e) => setCreateLon(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-slate-300">
                Heading (0–360°)
              </label>
              <input
                type="number"
                min={0}
                max={360}
                step="any"
                value={createHeading}
                onChange={(e) => setCreateHeading(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-300">
                Confidence (0–1)
              </label>
              <input
                type="number"
                min={0}
                max={1}
                step="0.01"
                value={createConf}
                onChange={(e) => setCreateConf(e.target.value)}
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Model Version
            </label>
            <input
              type="text"
              value={createModel}
              onChange={(e) => setCreateModel(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createSubmitting}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 font-semibold text-white hover:brightness-110 disabled:opacity-50"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              {createSubmitting ? "Creating..." : "Create Report"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Upload Images Modal */}
      <Modal
        open={Boolean(uploadTarget)}
        onClose={() => setUploadTarget(null)}
        title="Upload Report Images"
        subtitle={`POST /api/v1/reports/${uploadTarget?.id || ""}/images`}
      >
        <form onSubmit={handleUploadImages} className="space-y-4 text-xs">
          <div>
            <label className="mb-1.5 block font-medium text-slate-300">
              Original Road Image (JPEG/PNG/WebP, &le; 5MB)
            </label>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              required
              onChange={(e) => setOrigFile(e.target.files?.[0] || null)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
            />
          </div>
          <div>
            <label className="mb-1.5 block font-medium text-slate-300">
              Cropped Pothole Image (JPEG/PNG/WebP, &le; 5MB)
            </label>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              required
              onChange={(e) => setCropFile(e.target.files?.[0] || null)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setUploadTarget(null)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={uploading || !origFile || !cropFile}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 font-semibold text-white hover:brightness-110 disabled:opacity-50"
            >
              <ImagePlus className="h-3.5 w-3.5" />
              {uploading ? "Uploading..." : "Upload Images"}
            </button>
          </div>
        </form>
      </Modal>
    </AppShell>
  );
}

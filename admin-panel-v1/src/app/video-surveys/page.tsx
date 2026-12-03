"use client";

import React, { useState } from "react";
import { Film, Gauge, Layers, Play, Sparkles, Upload } from "lucide-react";
import { ApiError, proxyAssetUrl, urbanixApi } from "@/lib/api";
import type { VideoSurveyResponse } from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { HorizontalBarChart } from "@/components/ui/Charts";
import { StatCard } from "@/components/ui/StatCard";
import { useToast } from "@/components/ui/Toast";

export default function VideoSurveysPage() {
  const { pushToast } = useToast();

  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [telemetryFile, setTelemetryFile] = useState<File | null>(null);
  const [sampleFps, setSampleFps] = useState("5");
  const [userId, setUserId] = useState("anonymous");
  const [submitting, setSubmitting] = useState(false);

  const [survey, setSurvey] = useState<VideoSurveyResponse | null>(null);
  const [selectedFrameUrl, setSelectedFrameUrl] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!videoFile || !telemetryFile) {
      pushToast({
        type: "error",
        title: "Missing files",
        description: "Upload both an .mp4 road video and a 1-Hz telemetry .csv.",
      });
      return;
    }

    setSubmitting(true);
    setSurvey(null);
    setSelectedFrameUrl(null);

    try {
      const res = await urbanixApi.submitVideoSurvey({
        video: videoFile,
        telemetry: telemetryFile,
        sample_fps: Number(sampleFps) || 5,
        user_id: userId.trim() || "anonymous",
      });
      setSurvey(res);
      pushToast({
        type: "success",
        title: "Video survey processed",
        description: `${res.unique_canonical_potholes} unique potholes from ${res.raw_detections} raw detections`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Video survey failed",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-100">
            Road Video Survey Analyzer
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Process synchronized <code className="text-slate-300">.mp4</code>{" "}
            road surveys with 1-Hz GPS telemetry via{" "}
            <code className="text-slate-300">
              POST /api/v1/reports/video-survey
            </code>
            .
          </p>
        </div>

        <Card>
          <CardHeader
            title="Submit Video & GPS Telemetry"
            subtitle="Batched YOLO inference + GPS interpolation + spatial-temporal-visual deduplication"
            icon={<Upload className="h-4 w-4" />}
          />
          <CardBody>
            <form
              onSubmit={handleSubmit}
              className="grid grid-cols-1 gap-4 md:grid-cols-4 text-xs"
            >
              <div>
                <label className="mb-1.5 block font-medium text-slate-300">
                  Road Survey Video (.mp4)
                </label>
                <input
                  type="file"
                  accept="video/mp4"
                  required
                  onChange={(e) => setVideoFile(e.target.files?.[0] || null)}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-2.5 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
                />
              </div>
              <div>
                <label className="mb-1.5 block font-medium text-slate-300">
                  1-Hz GPS Telemetry (.csv)
                </label>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  required
                  onChange={(e) => setTelemetryFile(e.target.files?.[0] || null)}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-2.5 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
                />
              </div>
              <div>
                <label className="mb-1.5 block font-medium text-slate-300">
                  Sample FPS (0.1–60)
                </label>
                <input
                  type="number"
                  min={0.5}
                  max={60}
                  step={0.5}
                  value={sampleFps}
                  onChange={(e) => setSampleFps(e.target.value)}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                />
              </div>
              <div className="flex flex-col justify-between gap-2">
                <div>
                  <label className="mb-1.5 block font-medium text-slate-300">
                    User ID / anonymous
                  </label>
                  <input
                    type="text"
                    value={userId}
                    onChange={(e) => setUserId(e.target.value)}
                    className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
              </div>
              <div className="md:col-span-4 flex justify-end">
                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-5 py-2.5 font-semibold text-white shadow-lg shadow-cyan-500/20 hover:brightness-110 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  {submitting
                    ? "Processing Video Survey..."
                    : "Run Video Survey"}
                </button>
              </div>
            </form>
          </CardBody>
        </Card>

        {survey && (
          <div className="space-y-6 animate-fade-in">
            {/* Survey KPIs */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard
                label="Unique Potholes"
                value={survey.unique_canonical_potholes}
                sublabel={`From ${survey.raw_detections} raw detections`}
                icon={<Sparkles className="h-5 w-5" />}
                accent="cyan"
              />
              <StatCard
                label="Suppression Rate"
                value={`${(survey.duplicate_suppression_rate * 100).toFixed(1)}%`}
                sublabel="Duplicates suppressed"
                icon={<Layers className="h-5 w-5" />}
                accent="emerald"
              />
              <StatCard
                label="Frames Sampled"
                value={survey.total_frames_sampled}
                sublabel={`Duration ${survey.video_duration_sec.toFixed(1)}s`}
                icon={<Film className="h-5 w-5" />}
                accent="blue"
              />
              <StatCard
                label="Total Pipeline Time"
                value={`${survey.latency_breakdown_ms.total_pipeline_sec.toFixed(2)}s`}
                sublabel={`Node: ${survey.inference_node}`}
                icon={<Gauge className="h-5 w-5" />}
                accent="violet"
              />
            </div>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              {survey.annotated_video_url && (
                <Card>
                  <CardHeader
                    title="Annotated Survey Video"
                    subtitle={`Survey ${survey.survey_id}`}
                  />
                  <CardBody>
                    <video
                      controls
                      src={
                        proxyAssetUrl(survey.annotated_video_url) || undefined
                      }
                      className="w-full rounded-xl border border-white/[0.08] bg-black"
                    />
                  </CardBody>
                </Card>
              )}

              <Card>
                <CardHeader
                  title="Stage Latency Breakdown"
                  subtitle="Per-frame remote YOLO vs association latency"
                />
                <CardBody>
                  <HorizontalBarChart
                    unit=" ms"
                    data={[
                      {
                        label: "Avg Remote YOLO / Frame",
                        value: Number(
                          survey.latency_breakdown_ms.avg_remote_yolo_ms_per_frame.toFixed(
                            1
                          )
                        ),
                        color: "#06b6d4",
                      },
                      {
                        label: "Avg Association / Detection",
                        value: Number(
                          survey.latency_breakdown_ms.avg_association_ms.toFixed(
                            1
                          )
                        ),
                        color: "#10b981",
                      },
                    ]}
                  />
                </CardBody>
              </Card>
            </div>

            {/* Canonical Incidents Table */}
            <Card>
              <CardHeader
                title={`Canonical Incidents (${survey.canonical_incidents.length})`}
                subtitle="Click any incident to preview its representative annotated frame"
              />
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-white/[0.07] bg-white/[0.02] text-slate-400">
                      <th className="px-5 py-3 font-medium">Pothole ID</th>
                      <th className="px-4 py-3 font-medium">Severity</th>
                      <th className="px-4 py-3 font-medium">Confidence</th>
                      <th className="px-4 py-3 font-medium">Observations</th>
                      <th className="px-4 py-3 font-medium">Coordinates</th>
                      <th className="px-4 py-3 font-medium">New?</th>
                      <th className="px-5 py-3 text-right font-medium">
                        Frame
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {survey.canonical_incidents.map((inc) => (
                      <tr key={inc.pothole_id} className="hover:bg-white/[0.02]">
                        <td className="px-5 py-3 font-mono text-slate-200">
                          {inc.pothole_id}
                        </td>
                        <td className="px-4 py-3">
                          <Badge tone={statusTone(inc.severity)}>
                            {inc.severity}
                          </Badge>
                        </td>
                        <td className="px-4 py-3 font-mono text-slate-200">
                          {(inc.confidence * 100).toFixed(1)}%
                        </td>
                        <td className="px-4 py-3 font-mono text-slate-300">
                          {inc.observation_count}
                        </td>
                        <td className="px-4 py-3 font-mono text-slate-400">
                          {inc.latitude.toFixed(5)}, {inc.longitude.toFixed(5)}
                        </td>
                        <td className="px-4 py-3">
                          <Badge tone={inc.is_new_incident ? "cyan" : "neutral"}>
                            {inc.is_new_incident ? "New" : "Existing"}
                          </Badge>
                        </td>
                        <td className="px-5 py-3 text-right">
                          {inc.representative_frame_url && (
                            <button
                              type="button"
                              onClick={() =>
                                setSelectedFrameUrl(
                                  proxyAssetUrl(inc.representative_frame_url)
                                )
                              }
                              className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-300 hover:bg-cyan-500/20"
                            >
                              View Frame
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            {selectedFrameUrl && (
              <Card>
                <CardHeader
                  title="Representative Annotated Frame"
                  action={
                    <button
                      type="button"
                      onClick={() => setSelectedFrameUrl(null)}
                      className="text-xs text-slate-400 hover:text-slate-200"
                    >
                      Close
                    </button>
                  }
                />
                <CardBody>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={selectedFrameUrl}
                    alt="Representative annotated frame"
                    className="max-h-[480px] rounded-xl border border-white/[0.08]"
                  />
                </CardBody>
              </Card>
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}

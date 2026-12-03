"use client";

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Globe,
  Play,
  RotateCcw,
  Sparkles,
  Terminal,
  Upload,
  XCircle,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import type {
  DetectionResponse,
  PipelineProcessResponse,
  PipelineStreamEvent,
} from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { HorizontalBarChart } from "@/components/ui/Charts";
import {
  DetectionCanvas,
  type OverlayDetection,
} from "@/components/pipeline/DetectionCanvas";
import { useToast } from "@/components/ui/Toast";

type StageState = "pending" | "started" | "completed" | "failed";

const PIPELINE_STAGES: Array<{ id: string; label: string }> = [
  { id: "validation", label: "1. Input Validation" },
  { id: "detection", label: "2. YOLOv8s Detection" },
  { id: "storage_original", label: "3. Original Image Storage" },
  { id: "crop_generation", label: "4. Bounding-Box Crop Extraction" },
  { id: "crop_upload", label: "5. Crop Storage Upload" },
  { id: "report_creation", label: "6. Database Report Creation" },
  { id: "association", label: "7. Duplicate Association Engine" },
];

export default function PipelinePage() {
  const { pushToast } = useToast();
  const [mode, setMode] = useState<"stream" | "detect">("stream");

  // Shared preview image
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [overlays, setOverlays] = useState<OverlayDetection[]>([]);
  const [imageShape, setImageShape] = useState<number[] | null>(null);

  // Stream pipeline inputs
  const [latitude, setLatitude] = useState("28.7041");
  const [longitude, setLongitude] = useState("77.1025");
  const [heading, setHeading] = useState("180");
  const [observedAt, setObservedAt] = useState("");
  const [runningStream, setRunningStream] = useState(false);

  const [stages, setStages] = useState<Record<string, StageState>>({});
  const [logs, setLogs] = useState<
    Array<{ time: string; stage: string; message: string; error?: boolean }>
  >([]);
  const [finalResult, setFinalResult] =
    useState<PipelineProcessResponse | null>(null);

  // Standalone detector inputs
  const [detectSource, setDetectSource] = useState<"file" | "url">("file");
  const [detectImageUrl, setDetectImageUrl] = useState("");
  const [conf, setConf] = useState("0.25");
  const [iou, setIou] = useState("0.7");
  const [imgsz, setImgsz] = useState("640");
  const [runningDetect, setRunningDetect] = useState(false);
  const [detectResponse, setDetectResponse] =
    useState<DetectionResponse | null>(null);

  const handleFileChange = (selected: File | null) => {
    setFile(selected);
    setOverlays([]);
    setPreviewUrl((prev) => {
      if (prev && prev.startsWith("blob:")) URL.revokeObjectURL(prev);
      return selected ? URL.createObjectURL(selected) : null;
    });
  };

  useEffect(() => {
    return () => {
      if (previewUrl && previewUrl.startsWith("blob:")) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  function resetStreamState() {
    setStages({});
    setLogs([]);
    setFinalResult(null);
    setOverlays([]);
    setImageShape(null);
  }

  function appendLog(stage: string, message: string, error = false) {
    const time = new Date().toTimeString().split(" ")[0];
    setLogs((prev) => [...prev, { time, stage, message, error }]);
  }

  async function handleRunStream(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      pushToast({
        type: "error",
        title: "Missing image",
        description: "Select a JPEG, PNG, or WebP road image first.",
      });
      return;
    }
    resetStreamState();
    setRunningStream(true);
    appendLog("system", `Starting stream pipeline for ${file.name}`);

    try {
      await urbanixApi.processImageStream(
        {
          image: file,
          latitude: Number(latitude),
          longitude: Number(longitude),
          observed_at: observedAt.trim() || undefined,
          heading_degrees: heading.trim() ? Number(heading) : undefined,
        },
        (event: PipelineStreamEvent) => {
          const stage = event.stage || "info";
          const status = event.status || "";
          const isError = event.type === "error" || status === "failed";

          if (event.message) {
            appendLog(stage, event.message, isError);
          }

          if (stage !== "pipeline" && status) {
            setStages((prev) => ({
              ...prev,
              [stage]:
                status === "started"
                  ? "started"
                  : status === "completed"
                  ? "completed"
                  : status === "failed"
                  ? "failed"
                  : prev[stage] || "pending",
            }));
          }

          if (stage === "detection" && status === "completed") {
            const dets = event.data?.detections || [];
            setOverlays(dets);
            if (event.data?.image_shape) {
              setImageShape(event.data.image_shape);
            }
          }

          if (
            stage === "pipeline" &&
            status === "completed" &&
            event.data?.result
          ) {
            setFinalResult(event.data.result);
            pushToast({
              type: "success",
              title: "Pipeline completed",
              description: `${event.data.result.detections_count} detections, ${event.data.result.reports_created_count} reports created`,
            });
          }
        }
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : "Pipeline stream failed";
      appendLog("error", msg, true);
      pushToast({ type: "error", title: "Stream failed", description: msg });
    } finally {
      setRunningStream(false);
    }
  }

  async function handleRunDetect(e: React.FormEvent) {
    e.preventDefault();
    setRunningDetect(true);
    setDetectResponse(null);
    setOverlays([]);

    try {
      let res: DetectionResponse;
      if (detectSource === "file") {
        if (!file) {
          pushToast({
            type: "error",
            title: "Missing image file",
            description: "Please select an image file to detect.",
          });
          setRunningDetect(false);
          return;
        }
        res = await urbanixApi.detectImage(file, {
          conf: conf ? Number(conf) : undefined,
          iou: iou ? Number(iou) : undefined,
          imgsz: imgsz ? Number(imgsz) : undefined,
        });
      } else {
        const cleanUrl = detectImageUrl.trim();
        setPreviewUrl(cleanUrl);
        res = await urbanixApi.detectUrl({
          image_url: cleanUrl,
          confidence_threshold: conf ? Number(conf) : undefined,
          iou_threshold: iou ? Number(iou) : undefined,
          image_size: imgsz ? Number(imgsz) : undefined,
        });
      }
      setDetectResponse(res);
      setOverlays(res.detections);
      setImageShape(res.image_shape);
      pushToast({
        type: "success",
        title: "Detection complete",
        description: `Detected ${res.potholes_count} pothole(s) via ${res.model_version}`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Detection failed",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setRunningDetect(false);
    }
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-100">
              Detection &amp; Live Pipeline
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Execute end-to-end NDJSON streaming inference or test standalone
              YOLOv8s detection endpoints.
            </p>
          </div>
          <div className="inline-flex rounded-xl border border-white/[0.08] bg-[#0f1624] p-1">
            <button
              type="button"
              onClick={() => setMode("stream")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                mode === "stream"
                  ? "bg-cyan-500/15 text-cyan-300 border border-cyan-500/30"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              Streaming Pipeline
            </button>
            <button
              type="button"
              onClick={() => setMode("detect")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                mode === "detect"
                  ? "bg-cyan-500/15 text-cyan-300 border border-cyan-500/30"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Cpu className="h-3.5 w-3.5" />
              YOLOv8s Detector
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Left Controls */}
          <Card className="lg:col-span-4">
            <CardHeader
              title={
                mode === "stream"
                  ? "Pipeline Parameters"
                  : "Detector Parameters"
              }
              subtitle={
                mode === "stream"
                  ? "POST /api/v1/pipeline/process-image/stream"
                  : "POST /api/v1/detect/image | /url"
              }
              icon={<Upload className="h-4 w-4" />}
            />
            <CardBody>
              {mode === "stream" ? (
                <form onSubmit={handleRunStream} className="space-y-4 text-xs">
                  <div>
                    <label className="mb-1.5 block font-medium text-slate-300">
                      Road Observation Image (&le; 5MB)
                    </label>
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      required
                      onChange={(e) => {
                        handleFileChange(e.target.files?.[0] || null);
                      }}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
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
                        required
                        value={latitude}
                        onChange={(e) => setLatitude(e.target.value)}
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
                        required
                        value={longitude}
                        onChange={(e) => setLongitude(e.target.value)}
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
                        value={heading}
                        onChange={(e) => setHeading(e.target.value)}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-300">
                        Observed At (opt)
                      </label>
                      <input
                        type="text"
                        value={observedAt}
                        onChange={(e) => setObservedAt(e.target.value)}
                        placeholder="ISO-8601 UTC"
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                  </div>

                  <div className="flex gap-2 pt-1">
                    <button
                      type="submit"
                      disabled={runningStream}
                      className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2.5 font-semibold text-white shadow-lg shadow-cyan-500/20 hover:brightness-110 disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5" />
                      {runningStream ? "Streaming..." : "Run Live Pipeline"}
                    </button>
                    <button
                      type="button"
                      onClick={resetStreamState}
                      className="rounded-xl border border-white/[0.1] bg-white/[0.03] px-3 py-2 text-slate-300 hover:bg-white/[0.08]"
                      title="Reset state"
                    >
                      <RotateCcw className="h-4 w-4" />
                    </button>
                  </div>
                </form>
              ) : (
                <form onSubmit={handleRunDetect} className="space-y-4 text-xs">
                  <div className="grid grid-cols-2 rounded-xl border border-white/[0.06] bg-[#090d16] p-1">
                    <button
                      type="button"
                      onClick={() => setDetectSource("file")}
                      className={`rounded-lg py-1.5 font-medium transition ${
                        detectSource === "file"
                          ? "bg-white/[0.08] text-slate-100"
                          : "text-slate-400"
                      }`}
                    >
                      Image File
                    </button>
                    <button
                      type="button"
                      onClick={() => setDetectSource("url")}
                      className={`rounded-lg py-1.5 font-medium transition ${
                        detectSource === "url"
                          ? "bg-white/[0.08] text-slate-100"
                          : "text-slate-400"
                      }`}
                    >
                      Public URL
                    </button>
                  </div>

                  {detectSource === "file" ? (
                    <div>
                      <label className="mb-1.5 block font-medium text-slate-300">
                        Upload Image
                      </label>
                      <input
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        onChange={(e) => {
                          handleFileChange(e.target.files?.[0] || null);
                        }}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] p-2 text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-cyan-500/20 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-cyan-300"
                      />
                    </div>
                  ) : (
                    <div>
                      <label className="mb-1.5 block font-medium text-slate-300">
                        Public Image URL
                      </label>
                      <div className="relative">
                        <Globe className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                        <input
                          type="url"
                          required
                          value={detectImageUrl}
                          onChange={(e) => setDetectImageUrl(e.target.value)}
                          placeholder="https://example.com/road.jpg"
                          className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2 pl-8 pr-3 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                        />
                      </div>
                    </div>
                  )}

                  <div className="grid grid-cols-3 gap-2.5">
                    <div>
                      <label className="mb-1 block font-medium text-slate-400">
                        Conf
                      </label>
                      <input
                        type="number"
                        min={0.01}
                        max={1}
                        step={0.01}
                        value={conf}
                        onChange={(e) => setConf(e.target.value)}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-2.5 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-400">
                        IoU
                      </label>
                      <input
                        type="number"
                        min={0}
                        max={0.95}
                        step={0.05}
                        value={iou}
                        onChange={(e) => setIou(e.target.value)}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-2.5 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-400">
                        Imgsz
                      </label>
                      <input
                        type="number"
                        min={32}
                        max={1280}
                        step={32}
                        value={imgsz}
                        onChange={(e) => setImgsz(e.target.value)}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-2.5 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                  </div>

                  <button
                    type="submit"
                    disabled={runningDetect}
                    className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2.5 font-semibold text-white shadow-lg shadow-cyan-500/20 hover:brightness-110 disabled:opacity-50"
                  >
                    <Cpu className="h-3.5 w-3.5" />
                    {runningDetect ? "Running Inference..." : "Detect Potholes"}
                  </button>
                </form>
              )}
            </CardBody>
          </Card>

          {/* Right Viewport & Telemetry */}
          <div className="space-y-6 lg:col-span-8">
            <Card>
              <CardHeader
                title="Bounding-Box Detection Viewport"
                subtitle={
                  imageShape
                    ? `Resolution: ${imageShape[1]} × ${imageShape[0]} px`
                    : "Canvas-scaled YOLO predictions"
                }
                action={
                  <Badge tone={overlays.length > 0 ? "emerald" : "neutral"} dot>
                    {overlays.length} detection{overlays.length === 1 ? "" : "s"}
                  </Badge>
                }
              />
              <CardBody>
                <DetectionCanvas
                  imageSrc={previewUrl}
                  detections={overlays}
                  imageShape={imageShape}
                />
              </CardBody>
            </Card>

            {mode === "stream" ? (
              <>
                <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                  <Card>
                    <CardHeader title="Pipeline Stages" />
                    <CardBody className="space-y-2">
                      {PIPELINE_STAGES.map((st) => {
                        const state = stages[st.id] || "pending";
                        return (
                          <div
                            key={st.id}
                            className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs ${
                              state === "completed"
                                ? "border-emerald-500/30 bg-emerald-500/5 text-emerald-200"
                                : state === "started"
                                ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-200"
                                : state === "failed"
                                ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                                : "border-white/[0.06] bg-white/[0.02] text-slate-400"
                            }`}
                          >
                            <span className="font-medium">{st.label}</span>
                            <span className="inline-flex items-center gap-1 font-mono text-[11px] uppercase">
                              {state === "completed" && (
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                              )}
                              {state === "failed" && (
                                <XCircle className="h-3.5 w-3.5 text-rose-400" />
                              )}
                              {state}
                            </span>
                          </div>
                        );
                      })}
                    </CardBody>
                  </Card>

                  <Card>
                    <CardHeader
                      title="Live NDJSON Event Log"
                      icon={<Terminal className="h-4 w-4" />}
                    />
                    <CardBody>
                      <div className="h-64 overflow-y-auto rounded-xl border border-white/[0.07] bg-[#060910] p-3 font-mono text-[11px] space-y-1.5">
                        {logs.length === 0 ? (
                          <p className="text-slate-500">
                            Waiting for stream execution...
                          </p>
                        ) : (
                          logs.map((entry, idx) => (
                            <div key={idx} className="flex gap-2 leading-relaxed">
                              <span className="shrink-0 text-slate-500">
                                [{entry.time}]
                              </span>
                              <span className="shrink-0 font-semibold text-cyan-400">
                                {entry.stage}
                              </span>
                              <span
                                className={
                                  entry.error
                                    ? "text-rose-400"
                                    : "text-slate-200"
                                }
                              >
                                {entry.message}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </CardBody>
                  </Card>
                </div>

                {finalResult && (
                  <Card>
                    <CardHeader
                      title="Pipeline Execution Summary"
                      subtitle={`Status: ${finalResult.status}`}
                      action={
                        <Badge tone={statusTone(finalResult.status)}>
                          {finalResult.reports_created_count} report(s) created
                        </Badge>
                      }
                    />
                    <CardBody className="space-y-3 text-xs">
                      {finalResult.results.map((item) => (
                        <div
                          key={item.detection_index}
                          className="rounded-xl border border-white/[0.07] bg-[#090d16] p-3.5 flex flex-wrap items-center justify-between gap-3"
                        >
                          <div className="space-y-1">
                            <p className="font-semibold text-slate-100">
                              Detection #{item.detection_index + 1} ·{" "}
                              <span className="font-mono text-cyan-300">
                                {(item.confidence * 100).toFixed(1)}%
                              </span>
                            </p>
                            <p className="font-mono text-[11px] text-slate-400">
                              Report: {item.report_id || "—"} · Pothole:{" "}
                              {item.association?.canonical_pothole_id || "—"}
                            </p>
                          </div>
                          {item.association && (
                            <Badge tone="cyan">
                              {item.association.cluster_action || "evaluated"} (
                              {item.association.qualifying_candidates_count}{" "}
                              match)
                            </Badge>
                          )}
                        </div>
                      ))}
                    </CardBody>
                  </Card>
                )}
              </>
            ) : (
              detectResponse && (
                <Card>
                  <CardHeader
                    title="Inference Speed & Detections"
                    subtitle={`Model: ${detectResponse.model_version}`}
                  />
                  <CardBody className="space-y-5">
                    {detectResponse.speed && (
                      <HorizontalBarChart
                        unit=" ms"
                        data={[
                          {
                            label: "Preprocess",
                            value: Number(
                              (detectResponse.speed.preprocess_ms ?? 0).toFixed(
                                1
                              )
                            ),
                            color: "#3b82f6",
                          },
                          {
                            label: "Neural Inference",
                            value: Number(
                              (detectResponse.speed.inference_ms ?? 0).toFixed(
                                1
                              )
                            ),
                            color: "#06b6d4",
                          },
                          {
                            label: "Postprocess (NMS)",
                            value: Number(
                              (
                                detectResponse.speed.postprocess_ms ?? 0
                              ).toFixed(1)
                            ),
                            color: "#10b981",
                          },
                        ]}
                      />
                    )}
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {detectResponse.detections.map((d, i) => (
                        <div
                          key={i}
                          className="rounded-xl border border-white/[0.07] bg-[#090d16] p-3 text-xs"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-slate-100">
                              Detection #{i + 1} ({d.class_name})
                            </span>
                            <Badge tone="emerald">
                              {(d.confidence * 100).toFixed(1)}%
                            </Badge>
                          </div>
                          <p className="mt-1 font-mono text-[11px] text-slate-400">
                            x={Math.round(d.bounding_box.x)}, y=
                            {Math.round(d.bounding_box.y)}, w=
                            {Math.round(d.bounding_box.width)}, h=
                            {Math.round(d.bounding_box.height)}
                          </p>
                        </div>
                      ))}
                    </div>
                  </CardBody>
                </Card>
              )
            )}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

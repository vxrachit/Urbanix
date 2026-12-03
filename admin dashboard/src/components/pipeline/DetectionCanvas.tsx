"use client";

import React, { useCallback, useEffect, useRef } from "react";
import type { BoundingBox, BoxXYXY } from "@/lib/types";

export interface OverlayDetection {
  confidence: number;
  bounding_box?: BoundingBox;
  box_xyxy?: BoxXYXY;
  detection_index?: number;
}

const PALETTE = [
  { stroke: "#06b6d4", fill: "rgba(6, 182, 212, 0.16)", text: "#041e26" },
  { stroke: "#10b981", fill: "rgba(16, 185, 129, 0.16)", text: "#03261b" },
  { stroke: "#f59e0b", fill: "rgba(245, 158, 11, 0.16)", text: "#2e1a02" },
  { stroke: "#ec4899", fill: "rgba(236, 72, 153, 0.16)", text: "#ffffff" },
  { stroke: "#8b5cf6", fill: "rgba(139, 92, 246, 0.16)", text: "#ffffff" },
];

export function DetectionCanvas({
  imageSrc,
  detections,
  imageShape,
}: {
  imageSrc: string | null;
  detections: OverlayDetection[];
  imageShape?: number[] | null;
}) {
  const imgRef = useRef<HTMLImageElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const draw = useCallback(() => {
    const img = imgRef.current;
    const canvas = canvasRef.current;
    if (!img || !canvas) return;

    const displayW = img.clientWidth;
    const displayH = img.clientHeight;
    if (!displayW || !displayH) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(displayW * dpr);
    canvas.height = Math.round(displayH * dpr);

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, displayW, displayH);

    if (!detections || detections.length === 0) return;

    const natW =
      (imageShape && imageShape.length >= 2 ? imageShape[1] : img.naturalWidth) ||
      displayW;
    const natH =
      (imageShape && imageShape.length >= 2 ? imageShape[0] : img.naturalHeight) ||
      displayH;

    const scaleX = displayW / natW;
    const scaleY = displayH / natH;

    detections.forEach((det, idx) => {
      const color = PALETTE[idx % PALETTE.length];
      let x = 0;
      let y = 0;
      let w = 0;
      let h = 0;

      if (det.bounding_box) {
        x = det.bounding_box.x * scaleX;
        y = det.bounding_box.y * scaleY;
        w = det.bounding_box.width * scaleX;
        h = det.bounding_box.height * scaleY;
      } else if (det.box_xyxy) {
        x = det.box_xyxy.x1 * scaleX;
        y = det.box_xyxy.y1 * scaleY;
        w = (det.box_xyxy.x2 - det.box_xyxy.x1) * scaleX;
        h = (det.box_xyxy.y2 - det.box_xyxy.y1) * scaleY;
      }

      ctx.fillStyle = color.fill;
      ctx.fillRect(x, y, w, h);

      ctx.lineWidth = 2;
      ctx.strokeStyle = color.stroke;
      ctx.strokeRect(x, y, w, h);

      const labelNum =
        det.detection_index !== undefined ? det.detection_index + 1 : idx + 1;
      const confPct =
        typeof det.confidence === "number"
          ? `${(det.confidence * 100).toFixed(1)}%`
          : "";
      const label = `#${labelNum} ${confPct}`;

      ctx.font = "600 11px ui-monospace, SFMono-Regular, Menlo, monospace";
      const metrics = ctx.measureText(label);
      const badgeW = metrics.width + 10;
      const badgeH = 18;
      const badgeX = Math.max(0, Math.min(x, displayW - badgeW - 2));
      const badgeY = y - badgeH - 2 >= 0 ? y - badgeH - 2 : y + 2;

      ctx.fillStyle = color.stroke;
      ctx.fillRect(badgeX, badgeY, badgeW, badgeH);

      ctx.fillStyle = color.text;
      ctx.textBaseline = "middle";
      ctx.fillText(label, badgeX + 5, badgeY + badgeH / 2);
    });
  }, [detections, imageShape]);

  useEffect(() => {
    draw();
    window.addEventListener("resize", draw);
    return () => window.removeEventListener("resize", draw);
  }, [draw]);

  if (!imageSrc) {
    return (
      <div className="flex min-h-[280px] flex-col items-center justify-center rounded-xl border border-dashed border-white/[0.12] bg-[#060911] p-8 text-center">
        <p className="text-sm font-medium text-slate-300">
          No preview image selected
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Upload a road image or provide a URL to visualize YOLOv8s bounding
          boxes.
        </p>
      </div>
    );
  }

  return (
    <div className="flex items-center justify-center rounded-xl border border-white/[0.08] bg-[#060911] p-3 overflow-hidden">
      <div className="relative inline-block max-w-full leading-none">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          ref={imgRef}
          src={imageSrc}
          alt="Detection preview"
          onLoad={draw}
          className="block max-h-[480px] w-auto max-w-full rounded-lg select-none"
        />
        <canvas
          ref={canvasRef}
          className="pointer-events-none absolute inset-0 h-full w-full"
        />
      </div>
    </div>
  );
}

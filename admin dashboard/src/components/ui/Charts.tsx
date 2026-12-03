"use client";

import React from "react";

export interface ChartSegment {
  label: string;
  value: number;
  color: string;
}

export function DonutChart({
  segments,
  centerLabel,
  centerValue,
  size = 176,
}: {
  segments: ChartSegment[];
  centerLabel: string;
  centerValue: string | number;
  size?: number;
}) {
  const total = segments.reduce((acc, s) => acc + Math.max(0, s.value), 0);
  const strokeWidth = 20;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;

  const arcs = segments.reduce<
    Array<ChartSegment & { dash: number; offset: number; pct: number }>
  >((acc, seg) => {
    const prevSum = acc.reduce((sum, item) => sum + item.value, 0);
    const ratio = total > 0 ? Math.max(0, seg.value) / total : 0;
    const dash = ratio * circumference;
    const offset = -(prevSum / (total || 1)) * circumference;
    acc.push({
      ...seg,
      dash,
      offset,
      pct: Math.round(ratio * 100),
    });
    return acc;
  }, []);

  return (
    <div className="flex flex-col sm:flex-row items-center gap-6">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg width={size} height={size} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="transparent"
            stroke="rgba(255,255,255,0.06)"
            strokeWidth={strokeWidth}
          />
          {total > 0 &&
            arcs.map((arc) => (
              <circle
                key={arc.label}
                cx={size / 2}
                cy={size / 2}
                r={radius}
                fill="transparent"
                stroke={arc.color}
                strokeWidth={strokeWidth}
                strokeDasharray={`${arc.dash} ${circumference}`}
                strokeDashoffset={arc.offset}
                strokeLinecap="butt"
                className="transition-all duration-500 ease-out"
              />
            ))}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="font-mono text-2xl font-bold text-slate-100">
            {centerValue}
          </span>
          <span className="text-[11px] uppercase tracking-wider text-slate-400">
            {centerLabel}
          </span>
        </div>
      </div>

      <div className="flex-1 w-full space-y-2.5">
        {arcs.map((seg) => (
          <div
            key={seg.label}
            className="flex items-center justify-between gap-3 rounded-lg border border-white/[0.05] bg-white/[0.02] px-3 py-2"
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className="h-2.5 w-2.5 rounded-sm shrink-0"
                style={{ backgroundColor: seg.color }}
              />
              <span className="text-xs font-medium text-slate-300 truncate">
                {seg.label}
              </span>
            </div>
            <div className="flex items-center gap-2 shrink-0 font-mono text-xs">
              <span className="font-semibold text-slate-100">
                {seg.value.toLocaleString()}
              </span>
              <span className="text-slate-500 w-10 text-right">{seg.pct}%</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export interface BarDatum {
  label: string;
  value: number;
  color: string;
  hint?: string;
}

export function HorizontalBarChart({
  data,
  unit = "",
}: {
  data: BarDatum[];
  unit?: string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));

  return (
    <div className="space-y-3.5">
      {data.map((item) => {
        const widthPct = Math.max(0, Math.min(100, (item.value / max) * 100));
        return (
          <div key={item.label} className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-slate-300">{item.label}</span>
              <span className="font-mono font-semibold text-slate-100">
                {item.value.toLocaleString()}
                {unit}
                {item.hint && (
                  <span className="ml-1.5 font-normal text-slate-500">
                    ({item.hint})
                  </span>
                )}
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className="h-full rounded-full transition-all duration-500 ease-out"
                style={{
                  width: `${widthPct}%`,
                  backgroundColor: item.color,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

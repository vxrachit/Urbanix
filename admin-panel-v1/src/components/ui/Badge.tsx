import React from "react";

type BadgeTone =
  | "neutral"
  | "cyan"
  | "blue"
  | "emerald"
  | "amber"
  | "rose"
  | "violet";

const TONE_MAP: Record<BadgeTone, string> = {
  neutral: "bg-slate-500/15 text-slate-300 border-slate-500/25",
  cyan: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30",
  blue: "bg-blue-500/15 text-blue-300 border-blue-500/30",
  emerald: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  amber: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  rose: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  violet: "bg-violet-500/15 text-violet-300 border-violet-500/30",
};

export function Badge({
  children,
  tone = "neutral",
  className = "",
  dot = false,
}: {
  children: React.ReactNode;
  tone?: BadgeTone;
  className?: string;
  dot?: boolean;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium tracking-wide ${TONE_MAP[tone]} ${className}`}
    >
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

export function statusTone(status: string | null | undefined): BadgeTone {
  const s = (status || "").toLowerCase();
  if (["ok", "healthy", "repaired", "same", "success", "completed", "persisted", "true"].includes(s)) {
    return "emerald";
  }
  if (["active", "verified", "low"].includes(s)) {
    return "cyan";
  }
  if (["in_progress", "medium", "uncertain", "running", "partial_success"].includes(s)) {
    return "amber";
  }
  if (["rejected", "failed", "error", "high", "different", "false", "offline"].includes(s)) {
    return "rose";
  }
  if (["superadmin"].includes(s)) {
    return "violet";
  }
  if (["admin"].includes(s)) {
    return "blue";
  }
  return "neutral";
}

import React from "react";

interface StatCardProps {
  label: string;
  value: string | number;
  sublabel?: string;
  icon: React.ReactNode;
  accent?: "cyan" | "emerald" | "amber" | "blue" | "violet";
  loading?: boolean;
}

const ACCENTS: Record<NonNullable<StatCardProps["accent"]>, string> = {
  cyan: "bg-cyan-500/10 text-cyan-400 border-cyan-500/20",
  emerald: "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
  amber: "bg-amber-500/10 text-amber-400 border-amber-500/20",
  blue: "bg-blue-500/10 text-blue-400 border-blue-500/20",
  violet: "bg-violet-500/10 text-violet-400 border-violet-500/20",
};

export function StatCard({
  label,
  value,
  sublabel,
  icon,
  accent = "cyan",
  loading = false,
}: StatCardProps) {
  return (
    <div className="group rounded-xl border border-white/[0.08] bg-[#0f1624]/90 p-5 transition-all duration-200 hover:border-white/[0.15] hover:-translate-y-0.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
            {label}
          </p>
          {loading ? (
            <div className="mt-2.5 h-8 w-20 animate-pulse rounded-md bg-white/10" />
          ) : (
            <p className="mt-2 font-mono text-2xl font-bold tracking-tight text-slate-50">
              {value}
            </p>
          )}
          {sublabel && (
            <p className="mt-1.5 text-xs text-slate-400 truncate">{sublabel}</p>
          )}
        </div>
        <div
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border ${ACCENTS[accent]}`}
        >
          {icon}
        </div>
      </div>
    </div>
  );
}

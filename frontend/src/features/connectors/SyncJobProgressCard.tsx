"use client";

import type { SyncJobState } from "@/lib/types";

export function SyncJobProgressCard({ job }: { job: SyncJobState }) {
  const isRunning = job.status === "queued" || job.status === "running";
  const pct =
    job.total_discovered > 0
      ? Math.min(100, Math.round((job.processed / job.total_discovered) * 100))
      : 0;

  return (
    <div className="rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-300">
      <div className="flex items-center justify-between gap-2">
        <p className="truncate font-medium text-zinc-100">{job.message}</p>
        {job.total_discovered > 0 && (
          <span className="shrink-0 font-mono text-[10px] text-zinc-400">
            %{pct}
          </span>
        )}
      </div>

      {isRunning && (
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
          <div
            className="h-full rounded-full bg-indigo-400 transition-all duration-300"
            style={{
              width: `${job.total_discovered > 0 ? pct : 25}%`,
            }}
          />
        </div>
      )}

      <p className="mt-1.5 truncate font-mono text-[10px] text-zinc-500">
        Taranan: {job.total_discovered} · Yeni: {job.indexed} · Mükerrer:{" "}
        {job.duplicates} · Atlanan: {job.skipped} · Parça: {job.chunks_added}
        {job.redacted > 0 ? ` · Maskelenen: ${job.redacted}` : ""}
      </p>
      {job.current_item && isRunning && (
        <p className="mt-0.5 truncate text-[10px] text-zinc-400">
          İşleniyor: {job.current_item}
        </p>
      )}
    </div>
  );
}

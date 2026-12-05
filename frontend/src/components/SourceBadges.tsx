"use client";

import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { BookOpen, ChevronDown, FileText, Tag } from "lucide-react";
import type { SourceMetadata } from "@/lib/types";

interface SourceBadgesProps {
  sources: SourceMetadata[];
}

function formatUploadDate(iso: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("tr-TR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function SourceBadges({ sources }: SourceBadgesProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  if (!sources || sources.length === 0) return null;

  const activeSource =
    selectedIndex !== null ? sources[selectedIndex] ?? null : null;

  return (
    <div className="mt-3.5 border-t border-white/[0.07] pt-3">
      <div className="mb-2 flex items-center gap-1.5 text-[11px] font-medium text-zinc-500">
        <BookOpen className="h-3 w-3" />
        <span>Kaynaklar ({sources.length})</span>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {sources.map((src, idx) => {
          const isSelected = selectedIndex === idx;
          return (
            <motion.button
              key={`${src.content_hash}-${src.page ?? "p"}-${src.chunk_index ?? idx}`}
              type="button"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.2, delay: idx * 0.04 }}
              onClick={() => setSelectedIndex(isSelected ? null : idx)}
              className={`group inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] transition-all ${
                isSelected
                  ? "border-white/30 bg-white/[0.1] text-white"
                  : "border-white/10 bg-white/[0.03] text-zinc-300 hover:border-white/20 hover:bg-white/[0.06] hover:text-white"
              }`}
            >
              <FileText className="h-3 w-3 shrink-0 text-zinc-400 group-hover:text-zinc-200" />
              <span className="max-w-[170px] truncate font-medium">
                {src.filename}
              </span>
              {src.page !== null && (
                <span className="font-mono text-[10px] text-zinc-400">
                  · s.{src.page}
                </span>
              )}
              <span className="rounded bg-white/[0.07] px-1.5 py-px text-[10px] capitalize text-zinc-400">
                {src.category}
              </span>
              <ChevronDown
                className={`h-3 w-3 text-zinc-500 transition-transform ${
                  isSelected ? "rotate-180 text-zinc-200" : ""
                }`}
              />
            </motion.button>
          );
        })}
      </div>

      <AnimatePresence>
        {activeSource && (
          <motion.div
            initial={{ opacity: 0, height: 0, marginTop: 0 }}
            animate={{ opacity: 1, height: "auto", marginTop: 10 }}
            exit={{ opacity: 0, height: 0, marginTop: 0 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="overflow-hidden"
          >
            <div className="rounded-xl border border-white/10 bg-white/[0.025] p-3 text-xs backdrop-blur-md">
              <div className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
                <MetaField label="Dosya Adı" value={activeSource.filename} />
                <MetaField
                  label="Kategori"
                  value={activeSource.category}
                  icon={Tag}
                />
                <MetaField
                  label="Kaynak Türü"
                  value={
                    activeSource.source_type === "desktop"
                      ? "Masaüstü"
                      : activeSource.source_type === "local_file"
                        ? "Yerel Dosya"
                        : activeSource.source_type === "linkedin"
                          ? "LinkedIn"
                          : activeSource.source_type === "outlook"
                            ? "Outlook"
                            : activeSource.source_type === "gmail"
                              ? "Gmail"
                              : activeSource.source_type === "google_drive"
                                ? "Google Drive"
                                : activeSource.source_type
                  }
                />
                {activeSource.page !== null && (
                  <MetaField label="Sayfa" value={`Sayfa ${activeSource.page}`} />
                )}
                <MetaField
                  label="Tarih"
                  value={formatUploadDate(activeSource.upload_date)}
                />
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function MetaField({
  label,
  value,
  icon: Icon,
  mono = false,
}: {
  label: string;
  value: string;
  icon?: typeof Tag;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0">
      <p className="text-[10px] uppercase tracking-wider text-zinc-500">
        {label}
      </p>
      <p
        title={value}
        className={`mt-0.5 flex items-center gap-1 truncate text-[11px] text-zinc-200 ${
          mono ? "font-mono" : ""
        }`}
      >
        {Icon && <Icon className="h-3 w-3 shrink-0 text-zinc-500" />}
        <span className="truncate">{value}</span>
      </p>
    </div>
  );
}

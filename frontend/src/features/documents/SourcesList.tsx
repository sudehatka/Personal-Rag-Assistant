"use client";

import { AnimatePresence, motion } from "framer-motion";
import {
  Briefcase,
  Cloud,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Inbox,
  Loader2,
  Mail,
  Monitor,
  Presentation,
  Trash2,
} from "lucide-react";
import { DEFAULT_CATEGORIES, type SourceSummary } from "@/lib/types";

interface SourcesListProps {
  sources: SourceSummary[];
  loading: boolean;
  activeCategory: string | null;
  updatingHash?: string | null;
  deletingHash?: string | null;
  onSelectCategory: (category: string | null) => void;
  onUpdateCategory?: (contentHash: string, newCategory: string) => Promise<void>;
  onDeleteSource?: (contentHash: string, filename: string) => Promise<void>;
}

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

function getFileIcon(filename: string, sourceType: string) {
  if (sourceType === "desktop") return Monitor;
  if (sourceType === "linkedin") return Briefcase;
  if (sourceType === "outlook") return Inbox;
  if (sourceType === "gmail") return Mail;
  if (sourceType === "google_drive") return Cloud;
  const lower = filename.toLowerCase();
  if (lower.endsWith(".pdf")) return FileText;
  if (lower.endsWith(".md")) return FileCode2;
  if (lower.endsWith(".pptx")) return Presentation;
  if (lower.endsWith(".xlsx") || lower.endsWith(".csv")) return FileSpreadsheet;
  if (lower.endsWith(".docx")) return FileText;
  return FileText;
}

function formatDateShort(isoDate: string): string {
  if (!isoDate) return "";
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Intl.DateTimeFormat("tr-TR", {
    day: "2-digit",
    month: "short",
  }).format(parsed);
}

export function SourcesList({
  sources,
  loading,
  activeCategory,
  updatingHash = null,
  deletingHash = null,
  onSelectCategory,
  onUpdateCategory,
  onDeleteSource,
}: SourcesListProps) {
  if (loading && sources.length === 0) {
    return (
      <div className="space-y-2">
        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className="h-12 animate-pulse rounded-xl border border-white/[0.06] bg-white/[0.02]"
          />
        ))}
      </div>
    );
  }

  if (sources.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-white/[0.07] bg-white/[0.015] px-4 py-6 text-center">
        <FolderOpen className="mb-2 h-5 w-5 text-zinc-600" />
        <p className="text-xs font-medium text-zinc-400">
          Eşleşen belge bulunamadı
        </p>
        <p className="mt-1 text-[11px] leading-relaxed text-zinc-600">
          Belgelerini sohbete sürükleyip bırakabilir veya Masaüstü / hesap
          bağlantısı ile çekebilirsin.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-1.5">
      <AnimatePresence initial={false}>
        {sources.map((item, idx) => {
          const Icon = getFileIcon(item.filename, item.source_type);
          const isDesktop = item.source_type === "desktop";
          const isLinkedIn = item.source_type === "linkedin";
          const isOutlook = item.source_type === "outlook";
          const isGmail = item.source_type === "gmail";
          const isDrive = item.source_type === "google_drive";
          const isCategoryActive = activeCategory === item.category;
          const isUpdating = Boolean(
            updatingHash && updatingHash === item.content_hash
          );
          const isDeleting = Boolean(
            deletingHash && deletingHash === item.content_hash
          );
          const dateLabel = formatDateShort(item.upload_date);

          const categoryOptions = Array.from(
            new Set<string>([...DEFAULT_CATEGORIES, item.category])
          ).filter(Boolean);

          return (
            <motion.div
              key={item.content_hash || `${item.filename}-${idx}`}
              layout
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.18, delay: Math.min(idx * 0.015, 0.12) }}
              className={`group flex w-full items-center gap-2 rounded-xl border px-2.5 py-2 transition-all ${
                isCategoryActive
                  ? "border-white/20 bg-white/[0.06]"
                  : "border-white/[0.06] bg-white/[0.02] hover:border-white/15 hover:bg-white/[0.04]"
              }`}
            >
              <button
                type="button"
                onClick={() =>
                  onSelectCategory(isCategoryActive ? null : item.category)
                }
                title={`${item.filename} (${item.category}) — sohbeti bu kategoriye filtrele`}
                className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
              >
                <div
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border transition-colors ${
                    isDesktop
                      ? "border-emerald-400/25 bg-emerald-500/10 text-emerald-300"
                      : isLinkedIn
                        ? "border-sky-400/25 bg-sky-500/10 text-sky-400"
                        : isOutlook
                          ? "border-indigo-400/25 bg-indigo-500/10 text-indigo-300"
                          : isGmail
                            ? "border-rose-400/25 bg-rose-500/10 text-rose-300"
                            : isDrive
                              ? "border-amber-400/25 bg-amber-500/10 text-amber-300"
                              : "border-white/10 bg-zinc-900/80 text-zinc-400 group-hover:text-zinc-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                </div>

                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium text-zinc-200">
                    {item.filename}
                  </p>
                  <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-zinc-500">
                    {isDesktop && (
                      <span className="rounded border border-emerald-400/20 bg-emerald-500/10 px-1.5 py-px text-emerald-300">
                        Masaüstü
                      </span>
                    )}
                    {isLinkedIn && (
                      <span className="rounded border border-sky-400/20 bg-sky-500/10 px-1.5 py-px text-sky-300">
                        LinkedIn
                      </span>
                    )}
                    {isOutlook && (
                      <span className="rounded border border-indigo-400/20 bg-indigo-500/10 px-1.5 py-px text-indigo-300">
                        Outlook
                      </span>
                    )}
                    {isGmail && (
                      <span className="rounded border border-rose-400/20 bg-rose-500/10 px-1.5 py-px text-rose-300">
                        Gmail
                      </span>
                    )}
                    {isDrive && (
                      <span className="rounded border border-amber-400/20 bg-amber-500/10 px-1.5 py-px text-amber-300">
                        Drive
                      </span>
                    )}
                    {dateLabel && <span>{dateLabel}</span>}
                  </div>
                </div>
              </button>

              {/* Kategori Seçici + Silme */}
              <div className="flex shrink-0 items-center gap-1">
                {onUpdateCategory && item.content_hash ? (
                  <>
                    {isUpdating && (
                      <Loader2 className="h-3 w-3 animate-spin text-emerald-400" />
                    )}
                    <select
                      aria-label={`${item.filename} kategorisini değiştir`}
                      value={item.category}
                      disabled={isUpdating || isDeleting}
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => {
                        const next = e.target.value;
                        if (next && next !== item.category) {
                          void onUpdateCategory(item.content_hash, next);
                        }
                      }}
                      className="cursor-pointer rounded-lg border border-white/10 bg-zinc-900/90 px-2 py-1 text-[11px] font-medium text-zinc-200 transition-colors hover:border-white/25 focus:border-white/30 focus:outline-none disabled:opacity-50"
                    >
                      {categoryOptions.map((cat) => (
                        <option
                          key={cat}
                          value={cat}
                          className="bg-zinc-950 text-zinc-100"
                        >
                          {CATEGORY_LABELS[cat] ?? cat}
                        </option>
                      ))}
                    </select>
                  </>
                ) : (
                  <span className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-0.5 text-[10px] capitalize text-zinc-400">
                    {CATEGORY_LABELS[item.category] ?? item.category}
                  </span>
                )}

                {onDeleteSource && item.content_hash && (
                  <button
                    type="button"
                    disabled={isDeleting || isUpdating}
                    onClick={(e) => {
                      e.stopPropagation();
                      void onDeleteSource(item.content_hash, item.filename);
                    }}
                    title="Belgeyi bilgi tabanından kaldır"
                    aria-label={`${item.filename} belgesini sil`}
                    className="rounded-lg p-1.5 text-zinc-600 transition-colors hover:bg-rose-500/10 hover:text-rose-300 disabled:opacity-40"
                  >
                    {isDeleting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-400" />
                    ) : (
                      <Trash2 className="h-3.5 w-3.5" />
                    )}
                  </button>
                )}
              </div>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}

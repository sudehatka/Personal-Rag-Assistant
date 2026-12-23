"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  BookOpen,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  Eye,
  FileText,
  Loader2,
  Tag,
  X,
} from "lucide-react";
import { fetchSourceContent } from "@/lib/api";
import type { SourceContentResponse, SourceMetadata } from "@/lib/types";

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

function sourceTypeLabel(sourceType: string): string {
  switch (sourceType) {
    case "desktop":
      return "Masaüstü";
    case "local_file":
      return "Yerel Dosya";
    case "linkedin":
      return "LinkedIn";
    case "outlook":
      return "Outlook";
    case "gmail":
      return "Gmail";
    case "google_drive":
      return "Google Drive";
    default:
      return sourceType;
  }
}

export function SourceBadges({ sources }: SourceBadgesProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [viewerOpen, setViewerOpen] = useState(false);
  const [viewerLoading, setViewerLoading] = useState(false);
  const [viewerError, setViewerError] = useState<string | null>(null);
  const [viewerData, setViewerData] = useState<SourceContentResponse | null>(
    null
  );
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!viewerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setViewerOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [viewerOpen]);

  if (!sources || sources.length === 0) return null;

  const activeSource =
    selectedIndex !== null ? sources[selectedIndex] ?? null : null;

  const handleOpenFullContent = async (src: SourceMetadata) => {
    if (!src.content_hash) return;
    setViewerOpen(true);
    setViewerLoading(true);
    setViewerError(null);
    setViewerData(null);
    try {
      const data = await fetchSourceContent(src.content_hash);
      setViewerData(data);
    } catch {
      setViewerError("Belge veya e-posta içeriği yüklenemedi.");
    } finally {
      setViewerLoading(false);
    }
  };

  const handleCopyContent = async () => {
    if (!viewerData?.content) return;
    try {
      await navigator.clipboard.writeText(viewerData.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Kopyalama desteklenmiyorsa sessizce gec
    }
  };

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
              <span className="font-mono text-[10px] text-indigo-300">
                [{idx + 1}]
              </span>
              <FileText className="h-3 w-3 shrink-0 text-zinc-400 group-hover:text-zinc-200" />
              <span className="max-w-[260px] truncate font-medium">
                {src.title ?? src.filename}
              </span>
              {src.page !== null && (
                <span className="font-mono text-[10px] text-zinc-400">
                  · s.{src.page}
                </span>
              )}
              <span className="rounded bg-white/[0.07] px-1.5 py-px text-[10px] text-zinc-400">
                {sourceTypeLabel(src.source_type)}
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
                <MetaField
                  label="Dosya / Konu"
                  value={activeSource.title ?? activeSource.filename}
                />
                {activeSource.sender && (
                  <MetaField label="Gönderen" value={activeSource.sender} />
                )}
                {activeSource.location && (
                  <MetaField label="Konum" value={activeSource.location} />
                )}
                <MetaField
                  label="Kategori"
                  value={activeSource.category}
                  icon={Tag}
                />
                <MetaField
                  label="Kaynak Türü"
                  value={sourceTypeLabel(activeSource.source_type)}
                />
                {activeSource.page !== null && (
                  <MetaField label="Sayfa" value={`Sayfa ${activeSource.page}`} />
                )}
                <MetaField
                  label="Tarih"
                  value={formatUploadDate(activeSource.upload_date)}
                />
              </div>

              {activeSource.snippet && (
                <div className="mt-3">
                  <p className="text-[10px] uppercase tracking-wider text-zinc-500">
                    Cevabın dayandığı bölüm
                  </p>
                  <blockquote className="mt-1 max-h-32 overflow-y-auto whitespace-pre-wrap border-l-2 border-indigo-400/40 pl-2.5 text-[11px] leading-relaxed text-zinc-300">
                    {activeSource.snippet}
                  </blockquote>
                </div>
              )}

              {activeSource.content_hash && (
                <div className="mt-3 flex justify-end gap-2 border-t border-white/[0.07] pt-2.5">
                  {activeSource.url && (
                    <a
                      href={activeSource.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1 text-[11px] font-medium text-zinc-200 transition-colors hover:bg-white/[0.06]"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      <span>
                        {activeSource.source_type === "gmail"
                          ? "Gmail'de aç"
                          : "Drive'da aç"}
                      </span>
                    </a>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleOpenFullContent(activeSource)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/30 bg-indigo-500/15 px-3 py-1 text-[11px] font-medium text-indigo-200 transition-colors hover:bg-indigo-500/25"
                  >
                    <Eye className="h-3.5 w-3.5" />
                    <span>Tam İçeriği Görüntüle</span>
                  </button>
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Tam Belge / E-posta Görüntüleyici Modalı */}
      <AnimatePresence>
        {viewerOpen && (
          <div className="fixed inset-0 z-[80] flex items-center justify-center p-4">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setViewerOpen(false)}
              className="fixed inset-0 bg-black/75 backdrop-blur-sm"
            />
            <motion.div
              initial={{ opacity: 0, scale: 0.96, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 10 }}
              transition={{ duration: 0.16 }}
              className="relative z-10 flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl"
            >
              <div className="flex items-start justify-between gap-3 border-b border-white/10 px-4 py-3">
                <div className="min-w-0">
                  <h3 className="truncate text-sm font-semibold text-zinc-100">
                    {viewerData?.filename ?? activeSource?.title ?? "Kaynak"}
                  </h3>
                  {viewerData && (
                    <p className="mt-0.5 text-[11px] text-zinc-400">
                      {sourceTypeLabel(viewerData.source_type)} ·{" "}
                      {formatUploadDate(viewerData.upload_date)}
                      {viewerData.sender ? ` · ${viewerData.sender}` : ""} ·{" "}
                      {viewerData.chunk_count} parça
                    </p>
                  )}
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  {viewerData && (
                    <button
                      type="button"
                      onClick={() => void handleCopyContent()}
                      className="inline-flex items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1 text-[11px] text-zinc-300 transition-colors hover:bg-white/[0.06]"
                    >
                      {copied ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                          <span className="text-emerald-300">Kopyalandı</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          <span>Kopyala</span>
                        </>
                      )}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setViewerOpen(false)}
                    aria-label="Kapat"
                    className="rounded-lg p-1 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto p-4">
                {viewerLoading ? (
                  <div className="flex items-center justify-center gap-2 py-12 text-xs text-zinc-400">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>İçerik yükleniyor…</span>
                  </div>
                ) : viewerError ? (
                  <p className="py-8 text-center text-xs text-rose-400">
                    {viewerError}
                  </p>
                ) : (
                  <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-zinc-200">
                    {viewerData?.content}
                  </pre>
                )}
              </div>
            </motion.div>
          </div>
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

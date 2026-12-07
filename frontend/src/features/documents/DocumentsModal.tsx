"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Briefcase,
  Check,
  Cloud,
  Copy,
  DownloadCloud,
  FileText,
  HardDrive,
  Inbox,
  Loader2,
  Mail,
  Monitor,
  Plus,
  RefreshCw,
  Search,
  Square,
  X,
} from "lucide-react";
import {
  cancelSyncJob,
  fetchSourceContent,
  fetchSources,
  fetchSyncJob,
  startSyncJob,
} from "@/lib/api";
import type {
  DesktopStatusResponse,
  GoogleStatusResponse,
  OutlookStatusResponse,
  SourceContentResponse,
  SourceSummary,
  SourcesResponse,
  SyncJobState,
} from "@/lib/types";
import type { GoogleModalTab } from "@/features/connectors";
import { SourcesList } from "./SourcesList";

interface DocumentsModalProps {
  open: boolean;
  sourcesData: SourcesResponse | null;
  sourcesLoading: boolean;
  desktopStatus: DesktopStatusResponse | null;
  outlookStatus: OutlookStatusResponse | null;
  googleStatus: GoogleStatusResponse | null;
  selectedCategory: string | null;
  updatingCategoryHash: string | null;
  deletingSourceHash: string | null;
  onClose: () => void;
  onSelectCategory: (category: string | null) => void;
  onUpdateSourceCategory: (
    contentHash: string,
    newCategory: string
  ) => Promise<void>;
  onDeleteSource: (contentHash: string, filename: string) => Promise<void>;
  onRefreshSources: () => void;
  onOpenDesktopModal: () => void;
  onOpenLinkedInModal: () => void;
  onOpenOutlookModal: () => void;
  onOpenGoogleModal: (tab: GoogleModalTab) => void;
}

type AppFilterId =
  | "all"
  | "desktop"
  | "local_file"
  | "gmail"
  | "google_drive"
  | "outlook"
  | "linkedin";

const PAGE_SIZE = 50;

export function DocumentsModal({
  open,
  sourcesData,
  sourcesLoading,
  desktopStatus,
  outlookStatus,
  googleStatus,
  selectedCategory,
  updatingCategoryHash,
  deletingSourceHash,
  onClose,
  onSelectCategory,
  onUpdateSourceCategory,
  onDeleteSource,
  onRefreshSources,
  onOpenDesktopModal,
  onOpenLinkedInModal,
  onOpenOutlookModal,
  onOpenGoogleModal,
}: DocumentsModalProps) {
  const [appFilter, setAppFilter] = useState<AppFilterId>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");

  // Sayfalı veri durumu (donmayı sıfıra indirir)
  const [items, setItems] = useState<SourceSummary[]>([]);
  const [filteredTotal, setFilteredTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [typeCounts, setTypeCounts] = useState<Record<string, number>>({});
  const [totalSources, setTotalSources] = useState(0);
  const [pageLoading, setPageLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  // Tam içerik önizleme durumu
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewTitle, setPreviewTitle] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewData, setPreviewData] = useState<SourceContentResponse | null>(
    null
  );
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewCopied, setPreviewCopied] = useState(false);

  // Tümünü Çek arka plan işi
  const [allSyncJob, setAllSyncJob] = useState<SyncJobState | null>(null);
  const [startingAllSync, setStartingAllSync] = useState(false);

  // 200ms debounce
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(searchQuery), 200);
    return () => clearTimeout(t);
  }, [searchQuery]);

  // Escape tuşu: önce önizlemeyi, sonra modalı kapat
  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (previewOpen) {
          setPreviewOpen(false);
        } else {
          onClose();
        }
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, previewOpen, onClose]);

  const loadPage = useCallback(
    async (offset: number, append: boolean, signal?: { cancelled: boolean }) => {
      if (append) {
        setLoadingMore(true);
      } else {
        setPageLoading(true);
      }
      try {
        const res = await fetchSources({
          sourceType: appFilter,
          q: debouncedQuery,
          offset,
          limit: PAGE_SIZE,
        });
        if (signal?.cancelled) return;
        setItems((prev) => (append ? [...prev, ...res.sources] : res.sources));
        setFilteredTotal(res.filtered_total ?? res.total_sources);
        setHasMore(Boolean(res.has_more));
        setTotalSources(res.total_sources);
        if (res.type_counts) {
          setTypeCounts(res.type_counts);
        }
      } catch {
        // Backend kapalıysa mevcut listeyi koru
      } finally {
        if (!signal?.cancelled) {
          setPageLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [appFilter, debouncedQuery]
  );

  // Modal açıldığında, filtre veya arama değiştiğinde ilk 50 öğeyi çek
  useEffect(() => {
    if (!open) return;
    const signal = { cancelled: false };
    void loadPage(0, false, signal);
    return () => {
      signal.cancelled = true;
    };
  }, [open, loadPage, sourcesData?.total_sources, sourcesData?.total_chunks]);

  // Aktif "Tümünü Çek" işi çalışırken 1.2 saniyede bir ilerlemeyi güncelle
  const allSyncRunning = Boolean(
    allSyncJob &&
      (allSyncJob.status === "queued" || allSyncJob.status === "running")
  );
  useEffect(() => {
    if (!open || !allSyncRunning || !allSyncJob?.job_id) return;
    const jobId = allSyncJob.job_id;
    const timer = setInterval(() => {
      void fetchSyncJob(jobId)
        .then((next) => {
          setAllSyncJob(next);
          if (
            next.status === "completed" ||
            next.status === "cancelled" ||
            next.status === "failed"
          ) {
            onRefreshSources();
            void loadPage(0, false);
          }
        })
        .catch(() => {
          // Yoklama hatasını sessizce geç
        });
    }, 1200);
    return () => clearInterval(timer);
  }, [open, allSyncRunning, allSyncJob?.job_id, onRefreshSources, loadPage]);

  const counts = useMemo(() => {
    if (Object.keys(typeCounts).length > 0) return typeCounts;
    return sourcesData?.type_counts ?? {};
  }, [typeCounts, sourcesData?.type_counts]);

  const effectiveTotal = totalSources || sourcesData?.total_sources || 0;
  const desktopActive =
    Boolean(desktopStatus?.watcher_running) || (counts.desktop ?? 0) > 0;
  const outlookConnected = Boolean(outlookStatus?.connected);
  const gmailConnected = Boolean(
    googleStatus?.connected && googleStatus?.gmail_authorized
  );
  const driveConnected = Boolean(
    googleStatus?.connected && googleStatus?.drive_authorized
  );
  const linkedInConnected = (counts.linkedin ?? 0) > 0;
  const localHasDocs = (counts.local_file ?? 0) > 0;
  const anyCloudConnected = gmailConnected || driveConnected || outlookConnected;

  const connectedAppFilters = useMemo(() => {
    const list: {
      id: AppFilterId;
      label: string;
      count: number;
      icon: typeof Mail;
    }[] = [
      {
        id: "all",
        label: "Tümü",
        count: effectiveTotal,
        icon: FileText,
      },
    ];

    if (desktopActive) {
      list.push({
        id: "desktop",
        label: "Masaüstü",
        count: counts.desktop ?? 0,
        icon: Monitor,
      });
    }
    if (localHasDocs) {
      list.push({
        id: "local_file",
        label: "Yerel Dosyalar",
        count: counts.local_file ?? 0,
        icon: HardDrive,
      });
    }
    if (gmailConnected || (counts.gmail ?? 0) > 0) {
      list.push({
        id: "gmail",
        label: "Gmail",
        count: counts.gmail ?? 0,
        icon: Mail,
      });
    }
    if (driveConnected || (counts.google_drive ?? 0) > 0) {
      list.push({
        id: "google_drive",
        label: "Google Drive",
        count: counts.google_drive ?? 0,
        icon: Cloud,
      });
    }
    if (outlookConnected || (counts.outlook ?? 0) > 0) {
      list.push({
        id: "outlook",
        label: "Outlook",
        count: counts.outlook ?? 0,
        icon: Inbox,
      });
    }
    if (linkedInConnected) {
      list.push({
        id: "linkedin",
        label: "LinkedIn",
        count: counts.linkedin ?? 0,
        icon: Briefcase,
      });
    }
    return list;
  }, [
    effectiveTotal,
    counts,
    desktopActive,
    driveConnected,
    gmailConnected,
    linkedInConnected,
    localHasDocs,
    outlookConnected,
  ]);

  const handleViewSource = useCallback(
    async (contentHash: string, filename: string) => {
      setPreviewTitle(filename);
      setPreviewOpen(true);
      setPreviewLoading(true);
      setPreviewError(null);
      setPreviewData(null);
      try {
        setPreviewData(await fetchSourceContent(contentHash));
      } catch {
        setPreviewError("Belge veya e-posta içeriği yüklenemedi.");
      } finally {
        setPreviewLoading(false);
      }
    },
    []
  );

  const handleStartPullAll = async () => {
    if (startingAllSync || allSyncRunning) return;
    setStartingAllSync(true);
    try {
      const job = await startSyncJob({
        source: "all",
        limit: 0,
        exclude_promotions: false,
        exclude_security_emails: false,
        only_owned: false,
        redact_pii: true,
      });
      setAllSyncJob(job);
    } finally {
      setStartingAllSync(false);
    }
  };

  const handleCancelPullAll = async () => {
    if (!allSyncJob?.job_id) return;
    try {
      setAllSyncJob(await cancelSyncJob(allSyncJob.job_id));
    } catch {
      // Yoksay
    }
  };

  const handleCategoryUpdate = useCallback(
    async (contentHash: string, newCategory: string) => {
      await onUpdateSourceCategory(contentHash, newCategory);
      setItems((prev) =>
        prev.map((it) =>
          it.content_hash === contentHash ? { ...it, category: newCategory } : it
        )
      );
    },
    [onUpdateSourceCategory]
  );

  const handleDelete = useCallback(
    async (contentHash: string, filename: string) => {
      await onDeleteSource(contentHash, filename);
      setItems((prev) => prev.filter((it) => it.content_hash !== contentHash));
      setFilteredTotal((prev) => Math.max(0, prev - 1));
    },
    [onDeleteSource]
  );

  const progressPct =
    allSyncJob && allSyncJob.total_discovered > 0
      ? Math.min(
          100,
          Math.round((allSyncJob.processed / allSyncJob.total_discovered) * 100)
        )
      : 0;

  return (
    <AnimatePresence>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="documents-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={onClose}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          <motion.div
            initial={{ opacity: 0, y: 12, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.97 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 flex max-h-[86vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Başlık */}
            <div className="flex items-center justify-between gap-3 border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-amber-400/25 bg-amber-500/10 text-amber-300">
                  <FileText className="h-4 w-4" />
                </div>
                <div>
                  <h2
                    id="documents-modal-title"
                    className="text-sm font-semibold text-zinc-100"
                  >
                    Yüklü Belgeler
                    {effectiveTotal > 0 && (
                      <span className="ml-2 rounded-full bg-white/[0.06] px-2 py-0.5 text-[11px] font-normal text-zinc-400">
                        {effectiveTotal} kayıt
                      </span>
                    )}
                  </h2>
                  <p className="text-xs text-zinc-400">
                    Ara, içeriği incele, kategorisini düzenle veya tümünü çek.
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-1.5">
                {anyCloudConnected && (
                  <button
                    type="button"
                    disabled={startingAllSync || allSyncRunning}
                    onClick={() => void handleStartPullAll()}
                    title="Bağlı Gmail, Outlook ve Google Drive hesaplarındaki tüm mailleri ve belgeleri çek"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-400/30 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 transition-colors hover:bg-indigo-500/25 disabled:opacity-50"
                  >
                    {allSyncRunning || startingAllSync ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <DownloadCloud className="h-3.5 w-3.5" />
                    )}
                    <span className="hidden sm:inline">Tümünü Çek</span>
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => {
                    onRefreshSources();
                    void loadPage(0, false);
                  }}
                  disabled={sourcesLoading || pageLoading}
                  aria-label="Yenile"
                  className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
                >
                  <RefreshCw
                    className={`h-4 w-4 ${
                      sourcesLoading || pageLoading ? "animate-spin" : ""
                    }`}
                  />
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Kapat"
                  className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Tümünü Çek Arka Plan İlerleme Bandı */}
            {allSyncJob && (
              <div className="border-b border-white/[0.08] bg-indigo-500/[0.06] px-5 py-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-zinc-100">
                      {allSyncJob.message}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[10px] text-zinc-400">
                      Keşfedilen: {allSyncJob.total_discovered} · İndekslenen:{" "}
                      {allSyncJob.indexed} · Mükerrer: {allSyncJob.duplicates} ·
                      Parça: {allSyncJob.chunks_added}
                      {allSyncJob.current_item
                        ? ` · ${allSyncJob.current_item}`
                        : ""}
                    </p>
                  </div>
                  {allSyncRunning ? (
                    <button
                      type="button"
                      onClick={() => void handleCancelPullAll()}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-rose-400/30 bg-rose-500/15 px-2.5 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/25"
                    >
                      <Square className="h-3 w-3" />
                      Durdur
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setAllSyncJob(null)}
                      aria-label="Bilgiyi kapat"
                      className="rounded p-1 text-zinc-500 hover:text-zinc-200"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                {allSyncRunning && (
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full rounded-full bg-indigo-400 transition-all duration-300"
                      style={{
                        width: `${allSyncJob.total_discovered > 0 ? progressPct : 25}%`,
                      }}
                    />
                  </div>
                )}
              </div>
            )}

            {/* Bağlı Uygulamalar Filtresi + Arama Kutusu */}
            <div className="space-y-2.5 border-b border-white/[0.07] px-5 py-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {connectedAppFilters.map((item) => {
                  const Icon = item.icon;
                  const active = appFilter === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setAppFilter(item.id)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all ${
                        active
                          ? "border-zinc-100 bg-zinc-100 text-zinc-950"
                          : "border-white/10 bg-white/[0.03] text-zinc-300 hover:border-white/20 hover:bg-white/[0.07] hover:text-white"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      <span>{item.label}</span>
                      <span
                        className={`text-[10px] ${
                          active ? "text-zinc-600" : "text-zinc-500"
                        }`}
                      >
                        {item.count}
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-zinc-900/70 px-3 py-1.5 focus-within:border-white/25">
                <Search className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Belge veya e-posta ara…"
                  className="min-w-0 flex-1 bg-transparent text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    aria-label="Aramayı temizle"
                    className="rounded p-0.5 text-zinc-500 hover:text-zinc-200"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
            </div>

            {/* Sayfalı Yüklü Belgeler Listesi */}
            <div className="flex-1 overflow-y-auto px-5 py-4">
              <SourcesList
                sources={items}
                loading={pageLoading}
                activeCategory={selectedCategory}
                updatingHash={updatingCategoryHash}
                deletingHash={deletingSourceHash}
                onSelectCategory={(cat) => {
                  onSelectCategory(cat);
                  onClose();
                }}
                onViewSource={(hash, name) => void handleViewSource(hash, name)}
                onUpdateCategory={handleCategoryUpdate}
                onDeleteSource={handleDelete}
              />

              {items.length > 0 && (
                <div className="mt-4 flex flex-col items-center gap-2">
                  <p className="text-[11px] text-zinc-500">
                    Gösterilen: {items.length} / {filteredTotal}
                  </p>
                  {hasMore && (
                    <button
                      type="button"
                      disabled={loadingMore}
                      onClick={() => void loadPage(items.length, true)}
                      className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/[0.04] px-4 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:bg-white/[0.08] disabled:opacity-50"
                    >
                      {loadingMore && (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      )}
                      <span>Daha fazla göster (+{PAGE_SIZE})</span>
                    </button>
                  )}
                </div>
              )}
            </div>

            {/* Alt Kısayol: Masaüstü & Uygulama Bağlantıları */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.08] bg-white/[0.015] px-5 py-2.5">
              <span className="inline-flex items-center gap-1 text-[11px] text-zinc-500">
                <Plus className="h-3 w-3" />
                Kaynak / Senkronize Et:
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                <QuickAppButton
                  label="Masaüstü"
                  connected={Boolean(desktopStatus?.watcher_running)}
                  onClick={() => {
                    onClose();
                    onOpenDesktopModal();
                  }}
                />
                <QuickAppButton
                  label="Gmail"
                  connected={gmailConnected}
                  onClick={() => {
                    onClose();
                    onOpenGoogleModal("gmail");
                  }}
                />
                <QuickAppButton
                  label="Drive"
                  connected={driveConnected}
                  onClick={() => {
                    onClose();
                    onOpenGoogleModal("google_drive");
                  }}
                />
                <QuickAppButton
                  label="Outlook"
                  connected={outlookConnected}
                  onClick={() => {
                    onClose();
                    onOpenOutlookModal();
                  }}
                />
                <QuickAppButton
                  label="LinkedIn"
                  connected={linkedInConnected}
                  onClick={() => {
                    onClose();
                    onOpenLinkedInModal();
                  }}
                />
              </div>
            </div>
          </motion.div>

          {/* Tam İçerik Önizleme Penceresi */}
          {previewOpen && (
            <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
              <div
                onClick={() => setPreviewOpen(false)}
                className="fixed inset-0 bg-black/75 backdrop-blur-sm"
              />
              <div className="relative z-10 flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl">
                <div className="flex items-start justify-between gap-3 border-b border-white/10 px-4 py-3">
                  <div className="min-w-0">
                    <h3 className="truncate text-sm font-semibold text-zinc-100">
                      {previewData?.filename ?? previewTitle}
                    </h3>
                    {previewData && (
                      <p className="mt-0.5 text-[11px] text-zinc-400">
                        {previewData.source_type} ·{" "}
                        {previewData.upload_date.slice(0, 16).replace("T", " ")}
                        {previewData.sender ? ` · ${previewData.sender}` : ""} ·{" "}
                        {previewData.chunk_count} parça
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {previewData && (
                      <button
                        type="button"
                        onClick={() => {
                          void navigator.clipboard
                            .writeText(previewData.content)
                            .then(() => {
                              setPreviewCopied(true);
                              setTimeout(() => setPreviewCopied(false), 1800);
                            });
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-white/[0.06]"
                      >
                        {previewCopied ? (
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
                      onClick={() => setPreviewOpen(false)}
                      aria-label="Önizlemeyi kapat"
                      className="rounded-lg p-1 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto p-4">
                  {previewLoading ? (
                    <div className="flex items-center justify-center gap-2 py-12 text-xs text-zinc-400">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      <span>İçerik yükleniyor…</span>
                    </div>
                  ) : previewError ? (
                    <p className="py-8 text-center text-xs text-rose-400">
                      {previewError}
                    </p>
                  ) : (
                    <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-zinc-200">
                      {previewData?.content}
                    </pre>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </AnimatePresence>
  );
}

function QuickAppButton({
  label,
  connected,
  onClick,
}: {
  label: string;
  connected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition-colors hover:border-white/20 hover:bg-white/[0.07] hover:text-white"
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          connected ? "bg-emerald-400" : "bg-zinc-600"
        }`}
      />
      <span>{label}</span>
    </button>
  );
}

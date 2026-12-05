"use client";

import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Briefcase,
  Cloud,
  FileText,
  HardDrive,
  Inbox,
  Mail,
  Monitor,
  Plus,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import type {
  DesktopStatusResponse,
  GoogleStatusResponse,
  OutlookStatusResponse,
  SourcesResponse,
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

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  const allSources = useMemo(
    () => sourcesData?.sources ?? [],
    [sourcesData?.sources]
  );

  const counts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const src of allSources) {
      map[src.source_type] = (map[src.source_type] ?? 0) + 1;
    }
    return map;
  }, [allSources]);

  const desktopActive = Boolean(desktopStatus?.watcher_running) || (counts.desktop ?? 0) > 0;
  const outlookConnected = Boolean(outlookStatus?.connected);
  const gmailConnected = Boolean(
    googleStatus?.connected && googleStatus?.gmail_authorized
  );
  const driveConnected = Boolean(
    googleStatus?.connected && googleStatus?.drive_authorized
  );
  const linkedInConnected = (counts.linkedin ?? 0) > 0;
  const localHasDocs = (counts.local_file ?? 0) > 0;

  // Yalnızca bağlı olan veya belgesi bulunan uygulamaları filtre çubuğunda göster
  const connectedAppFilters = useMemo(() => {
    const items: {
      id: AppFilterId;
      label: string;
      count: number;
      icon: typeof Mail;
    }[] = [
      {
        id: "all",
        label: "Tümü",
        count: allSources.length,
        icon: FileText,
      },
    ];

    if (desktopActive) {
      items.push({
        id: "desktop",
        label: "Masaüstü",
        count: counts.desktop ?? 0,
        icon: Monitor,
      });
    }
    if (localHasDocs) {
      items.push({
        id: "local_file",
        label: "Yerel Dosyalar",
        count: counts.local_file ?? 0,
        icon: HardDrive,
      });
    }
    if (gmailConnected || (counts.gmail ?? 0) > 0) {
      items.push({
        id: "gmail",
        label: "Gmail",
        count: counts.gmail ?? 0,
        icon: Mail,
      });
    }
    if (driveConnected || (counts.google_drive ?? 0) > 0) {
      items.push({
        id: "google_drive",
        label: "Google Drive",
        count: counts.google_drive ?? 0,
        icon: Cloud,
      });
    }
    if (outlookConnected || (counts.outlook ?? 0) > 0) {
      items.push({
        id: "outlook",
        label: "Outlook",
        count: counts.outlook ?? 0,
        icon: Inbox,
      });
    }
    if (linkedInConnected) {
      items.push({
        id: "linkedin",
        label: "LinkedIn",
        count: counts.linkedin ?? 0,
        icon: Briefcase,
      });
    }
    return items;
  }, [
    allSources.length,
    counts,
    desktopActive,
    driveConnected,
    gmailConnected,
    linkedInConnected,
    localHasDocs,
    outlookConnected,
  ]);

  const filteredSources = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allSources.filter((s) => {
      if (appFilter !== "all" && s.source_type !== appFilter) return false;
      if (q) {
        const matchName = s.filename.toLowerCase().includes(q);
        const matchCat = s.category.toLowerCase().includes(q);
        return matchName || matchCat;
      }
      return true;
    });
  }, [allSources, appFilter, searchQuery]);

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
            transition={{ duration: 0.2 }}
            onClick={onClose}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 flex max-h-[86vh] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Başlık */}
            <div className="flex items-center justify-between gap-4 border-b border-white/10 px-5 py-4">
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
                  </h2>
                  <p className="text-xs text-zinc-400">
                    Ara, kategorisini düzenle veya bağlı uygulamalara göre
                    filtrele.
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={onRefreshSources}
                  disabled={sourcesLoading}
                  aria-label="Yenile"
                  className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
                >
                  <RefreshCw
                    className={`h-4 w-4 ${sourcesLoading ? "animate-spin" : ""}`}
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

            {/* Filtrelenmiş Yüklü Belgeler Listesi */}
            <div className="flex-1 overflow-y-auto px-5 py-4">
              <SourcesList
                sources={filteredSources}
                loading={sourcesLoading}
                activeCategory={selectedCategory}
                updatingHash={updatingCategoryHash}
                deletingHash={deletingSourceHash}
                onSelectCategory={(cat) => {
                  onSelectCategory(cat);
                  onClose();
                }}
                onUpdateCategory={onUpdateSourceCategory}
                onDeleteSource={onDeleteSource}
              />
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

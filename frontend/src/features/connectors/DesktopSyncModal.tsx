"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  FolderPlus,
  Loader2,
  Monitor,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  fetchDesktopStatus,
  updateDesktopConfig,
} from "@/lib/api";
import {
  DEFAULT_CATEGORIES,
  type DesktopStatusResponse,
  type DesktopSyncResponse,
} from "@/lib/types";

interface DesktopSyncModalProps {
  open: boolean;
  desktopStatus: DesktopStatusResponse | null;
  isSyncing: boolean;
  onClose: () => void;
  onStatusChange: (status: DesktopStatusResponse) => void;
  onSyncDesktop: (
    category: string,
    redactPii: boolean
  ) => Promise<DesktopSyncResponse | null>;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

export function DesktopSyncModal({
  open,
  desktopStatus,
  isSyncing,
  onClose,
  onStatusChange,
  onSyncDesktop,
  onNotify,
}: DesktopSyncModalProps) {
  const [newFolder, setNewFolder] = useState("");
  const [savingConfig, setSavingConfig] = useState(false);
  const [lastSync, setLastSync] = useState<DesktopSyncResponse | null>(null);

  const folders = desktopStatus?.folders ?? [];
  const autoWatch = desktopStatus?.auto_watch ?? true;
  const watcherRunning = desktopStatus?.watcher_running ?? false;
  const recursive = desktopStatus?.recursive ?? true;
  const redactPii = desktopStatus?.redact_pii ?? true;
  const selectedCategory = desktopStatus?.category ?? "genel";

  useEffect(() => {
    if (!open) return;
    let active = true;
    void fetchDesktopStatus()
      .then((st) => {
        if (active) onStatusChange(st);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [open, onStatusChange]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && !isSyncing) onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, isSyncing, onClose]);

  const applyConfig = async (
    patch: Parameters<typeof updateDesktopConfig>[0]
  ) => {
    setSavingConfig(true);
    try {
      const updated = await updateDesktopConfig(patch);
      onStatusChange(updated);
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Ayar güncellenemedi",
        description:
          err instanceof ApiError
            ? err.message
            : `Sunucuya ulaşılamadı (${API_BASE_URL}).`,
      });
    } finally {
      setSavingConfig(false);
    }
  };

  const handleAddFolder = async () => {
    const trimmed = newFolder.trim();
    if (!trimmed) return;
    await applyConfig({ folders: [...folders, trimmed] });
    setNewFolder("");
  };

  const handleRemoveFolder = async (folderToRemove: string) => {
    const next = folders.filter((f) => f !== folderToRemove);
    if (next.length === 0) {
      onNotify({
        variant: "warning",
        title: "En az bir klasör gerekli",
        description: "İzlenecek en az bir klasör kalmalıdır.",
      });
      return;
    }
    await applyConfig({ folders: next });
  };

  const handleSync = async () => {
    const res = await onSyncDesktop(selectedCategory, redactPii);
    if (res) {
      setLastSync(res);
      try {
        onStatusChange(await fetchDesktopStatus());
      } catch {}
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="desktop-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => !isSyncing && onClose()}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 flex max-h-[88vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Başlık */}
            <div className="flex items-start justify-between gap-4 border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-emerald-400/25 bg-emerald-500/10 text-emerald-300">
                  <Monitor className="h-5 w-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2
                      id="desktop-modal-title"
                      className="text-sm font-semibold text-zinc-100"
                    >
                      Masaüstü &amp; Klasör İzleyici
                    </h2>
                    {watcherRunning && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                        Canlı İzliyor
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    PDF, Word, Excel, PowerPoint, TXT, MD ve CSV belgelerini
                    otomatik okur.
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={isSyncing}
                onClick={onClose}
                aria-label="Kapat"
                className="rounded-lg p-1.5 text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* İçerik */}
            <div className="space-y-4 overflow-y-auto px-5 py-5">
              {/* İzlenen Klasörler */}
              <div className="space-y-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  İzlenen Klasörler
                </p>
                <div className="space-y-1.5">
                  {folders.map((folder) => (
                    <div
                      key={folder}
                      className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-zinc-200"
                    >
                      <span className="truncate font-mono text-[11px]">
                        {folder}
                      </span>
                      {folders.length > 1 && (
                        <button
                          type="button"
                          disabled={savingConfig || isSyncing}
                          onClick={() => void handleRemoveFolder(folder)}
                          aria-label="Klasörü kaldır"
                          className="shrink-0 rounded-md p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>

                {/* Ek Klasör Ekle */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void handleAddFolder();
                  }}
                  className="flex items-center gap-2"
                >
                  <input
                    type="text"
                    value={newFolder}
                    disabled={savingConfig || isSyncing}
                    onChange={(e) => setNewFolder(e.target.value)}
                    placeholder="Başka klasör yolu ekle (örn: C:\Users\Kullanici\Documents)"
                    className="min-w-0 flex-1 rounded-xl border border-white/10 bg-zinc-900/70 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-white/25 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={!newFolder.trim() || savingConfig || isSyncing}
                    className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-white/10 bg-white/[0.05] px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-white/[0.1] disabled:opacity-40"
                  >
                    <FolderPlus className="h-3.5 w-3.5" />
                    Ekle
                  </button>
                </form>
              </div>

              {/* Kategori */}
              <div className="space-y-1.5">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  Varsayılan Kategori
                </p>
                <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                  {DEFAULT_CATEGORIES.map((cat) => {
                    const active = selectedCategory === cat;
                    return (
                      <button
                        key={cat}
                        type="button"
                        disabled={savingConfig || isSyncing}
                        onClick={() => void applyConfig({ category: cat })}
                        className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                          active
                            ? "text-zinc-950"
                            : "text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {active && (
                          <motion.span
                            layoutId="desktop-cat-pill"
                            transition={{
                              type: "spring",
                              stiffness: 420,
                              damping: 32,
                            }}
                            className="absolute inset-0 rounded-lg bg-zinc-100"
                          />
                        )}
                        <span className="relative z-10">
                          {CATEGORY_LABELS[cat] ?? cat}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Otomatik İzleme & Gizlilik Anahtarları */}
              <div className="space-y-2 rounded-xl border border-emerald-500/15 bg-emerald-500/[0.03] p-3">
                <ToggleRow
                  checked={autoWatch}
                  disabled={savingConfig || isSyncing}
                  onChange={(v) => void applyConfig({ auto_watch: v })}
                  title="Otomatik İzle (Anında Entegre Et)"
                  description="Masaüstüne yeni bir belge attığında saniyeler içinde otomatik okur."
                />
                <ToggleRow
                  checked={recursive}
                  disabled={savingConfig || isSyncing}
                  onChange={(v) => void applyConfig({ recursive: v })}
                  title="Alt klasörleri de tara"
                  description="Masaüstündeki klasörlerin içindeki belgeleri de dahil et."
                />
                <ToggleRow
                  checked={redactPii}
                  disabled={savingConfig || isSyncing}
                  onChange={(v) => void applyConfig({ redact_pii: v })}
                  title="Kişisel bilgileri gizle"
                  description="TC kimlik, IBAN, kart numarası ve şifreler otomatik gizlenir."
                />
              </div>

              {/* Şimdi Tara Butonu */}
              <button
                type="button"
                disabled={isSyncing}
                onClick={() => void handleSync()}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
              >
                {isSyncing ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>Masaüstü belgeleri taranıyor...</span>
                  </>
                ) : (
                  <>
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Masaüstündeki Tüm Belgeleri Şimdi Tara</span>
                  </>
                )}
              </button>

              {lastSync && (
                <div className="rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-300">
                  <p className="font-medium text-zinc-100">
                    {lastSync.message}
                  </p>
                  <p className="mt-1 font-mono text-[10px] text-zinc-500">
                    Taranan: {lastSync.scanned_count} · Yeni:{" "}
                    {lastSync.indexed_count} · Mevcut:{" "}
                    {lastSync.duplicate_count} · Maskelenen:{" "}
                    {lastSync.redacted_items_count}
                  </p>
                </div>
              )}

              <div className="flex items-start gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 text-[11px] leading-relaxed text-zinc-400">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                <p>
                  Dosyaların kopyalanmadan doğrudan yerinden okunur ve yalnızca
                  bilgisayarındaki yerel veritabanında işlenir.
                </p>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

function ToggleRow({
  checked,
  disabled,
  onChange,
  title,
  description,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
  title: string;
  description: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-white/[0.06] bg-black/25 px-2.5 py-2">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded border-white/20 bg-zinc-900 accent-emerald-400"
      />
      <div className="min-w-0">
        <p className="text-xs font-medium text-zinc-200">{title}</p>
        <p className="text-[11px] leading-snug text-zinc-500">{description}</p>
      </div>
    </label>
  );
}

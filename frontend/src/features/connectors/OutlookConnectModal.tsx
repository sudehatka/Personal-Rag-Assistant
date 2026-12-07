"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Inbox,
  KeyRound,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Square,
  X,
} from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  cancelSyncJob,
  fetchOutlookStatus,
  fetchSyncJob,
  startOutlookAuth,
  startSyncJob,
} from "@/lib/api";
import {
  DEFAULT_CATEGORIES,
  type OutlookAuthStartResponse,
  type OutlookStatusResponse,
  type SyncJobState,
} from "@/lib/types";
import { SyncJobProgressCard } from "./SyncJobProgressCard";

interface OutlookConnectModalProps {
  open: boolean;
  outlookStatus: OutlookStatusResponse | null;
  isSyncing: boolean;
  onClose: () => void;
  onStatusChange: (status: OutlookStatusResponse) => void;
  onRefreshSources?: () => void;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const SYNC_LIMIT_OPTIONS = [0, 50, 200] as const;

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

export function OutlookConnectModal({
  open,
  outlookStatus,
  isSyncing,
  onClose,
  onStatusChange,
  onRefreshSources,
  onNotify,
}: OutlookConnectModalProps) {
  const [clientId, setClientId] = useState(
    outlookStatus?.client_id ?? "e46a17ff-4d6e-43af-a813-a01e7edaae59"
  );
  const [isStartingAuth, setIsStartingAuth] = useState(false);
  const [deviceFlow, setDeviceFlow] = useState<OutlookAuthStartResponse | null>(
    null
  );
  const [copiedCode, setCopiedCode] = useState(false);

  const [selectedLimit, setSelectedLimit] = useState<number>(0);
  const [selectedCategory, setSelectedCategory] = useState<string>("iş");
  const [outlookJob, setOutlookJob] = useState<SyncJobState | null>(null);
  const [startingJob, setStartingJob] = useState(false);

  const jobRunning = Boolean(
    outlookJob &&
      (outlookJob.status === "queued" || outlookJob.status === "running")
  );
  const isBusy = isSyncing || startingJob || jobRunning;

  const isConnected = Boolean(outlookStatus?.connected);
  const isWaitingForAuth = Boolean(
    !isConnected &&
      (deviceFlow?.status === "pending" || outlookStatus?.auth_in_progress)
  );

  // Modal açıldığında güncel durumu çek ve Client ID alanını senkronla
  useEffect(() => {
    if (!open) return;
    let active = true;
    void fetchOutlookStatus()
      .then((status) => {
        if (!active) return;
        onStatusChange(status);
        if (status.client_id) {
          setClientId(status.client_id);
        }
      })
      .catch(() => {
        // Backend kapalıysa mevcut durumu koru
      });
    return () => {
      active = false;
    };
  }, [open, onStatusChange]);

  // Escape ile kapat
  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !isBusy) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, isBusy, onClose]);

  // Aktif Outlook arka plan işini 1.2 sn aralıkla yokla
  useEffect(() => {
    if (!open || !jobRunning || !outlookJob?.job_id) return;
    const jobId = outlookJob.job_id;
    const timer = setInterval(() => {
      void fetchSyncJob(jobId)
        .then((next) => {
          setOutlookJob(next);
          if (next.status === "completed") {
            onRefreshSources?.();
            onNotify({
              variant: next.indexed > 0 ? "success" : "info",
              title:
                next.indexed > 0
                  ? `${next.indexed} Outlook e-postası indekslendi`
                  : "Outlook senkronizasyonu tamamlandı",
              description: next.message,
            });
          } else if (next.status === "failed") {
            onNotify({
              variant: "error",
              title: "Outlook senkronizasyonu başarısız",
              description: next.error ?? next.message,
            });
          }
        })
        .catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [open, jobRunning, outlookJob?.job_id, onRefreshSources, onNotify]);

  // Device Code onayı beklenirken arka planda 3 saniyede bir durumu yokla (polling)
  useEffect(() => {
    if (!open || !isWaitingForAuth) return;

    const intervalMs = Math.max((deviceFlow?.interval ?? 3) * 1000, 3000);
    const timer = setInterval(() => {
      void fetchOutlookStatus()
        .then((status) => {
          onStatusChange(status);
          if (status.connected) {
            setDeviceFlow(null);
            onNotify({
              variant: "success",
              title: "Outlook bağlantısı kuruldu",
              description: status.account_username
                ? `${status.account_username} hesabı yerel önbelleğe kaydedildi.`
                : "Microsoft hesabınız başarıyla doğrulandı.",
            });
          } else if (!status.auth_in_progress && status.error) {
            setDeviceFlow(null);
            onNotify({
              variant: "error",
              title: "Outlook kimlik doğrulaması başarısız",
              description: status.error,
            });
          }
        })
        .catch(() => {
          // Geçici ağ hatalarında sonraki yoklamayı bekle
        });
    }, intervalMs);

    return () => clearInterval(timer);
  }, [open, isWaitingForAuth, deviceFlow?.interval, onStatusChange, onNotify]);

  const handleStartAuth = async () => {
    const trimmed = clientId.trim();
    if (!trimmed) {
      onNotify({
        variant: "error",
        title: "Client ID gerekli",
        description: "Lütfen geçerli bir Microsoft Uygulama (Client) ID girin.",
      });
      return;
    }

    setIsStartingAuth(true);
    try {
      const response = await startOutlookAuth(trimmed);
      if (response.status === "already_connected") {
        setDeviceFlow(null);
        const fresh = await fetchOutlookStatus();
        onStatusChange(fresh);
        onNotify({
          variant: "success",
          title: "Outlook zaten bağlı",
          description: response.message,
        });
      } else {
        setDeviceFlow(response);
      }
    } catch (err) {
      const detail =
        err instanceof ApiError
          ? err.message
          : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
      onNotify({
        variant: "error",
        title: "Microsoft bağlantısı başlatılamadı",
        description: detail,
      });
    } finally {
      setIsStartingAuth(false);
    }
  };

  const handleCopyCode = async () => {
    if (!deviceFlow?.user_code) return;
    try {
      await navigator.clipboard.writeText(deviceFlow.user_code);
      setCopiedCode(true);
      setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      // Clipboard API engellenirse sessizce geç
    }
  };

  const handleSync = async () => {
    setStartingJob(true);
    try {
      const job = await startSyncJob({
        source: "outlook",
        limit: selectedLimit,
        category: selectedCategory,
        redact_pii: true,
      });
      setOutlookJob(job);
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Outlook senkronizasyonu başlatılamadı",
        description:
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`,
      });
    } finally {
      setStartingJob(false);
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="outlook-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          {/* Arka Plan Karartma */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => !isSyncing && onClose()}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          {/* Modal Kartı */}
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 w-full max-w-lg overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Üst Başlık */}
            <div className="flex items-start justify-between gap-4 border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-indigo-400/25 bg-indigo-500/10 text-indigo-300">
                  <Inbox className="h-5 w-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2
                      id="outlook-modal-title"
                      className="text-sm font-semibold tracking-tight text-zinc-100"
                    >
                      Outlook · Microsoft Graph
                    </h2>
                    {isConnected ? (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                        Bağlı
                      </span>
                    ) : (
                      <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] font-medium text-zinc-400">
                        Device Code Flow
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    Salt-okunur{" "}
                    <span className="font-mono text-zinc-300">Mail.Read</span>{" "}
                    izniyle e-postalarınızı yerel RAG deposuna senkronize edin.
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={isSyncing}
                onClick={onClose}
                aria-label="Modalı kapat"
                className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* İçerik */}
            <div className="space-y-4 px-5 py-5">
              {!isConnected ? (
                <>
                  {/* Client ID Girişi */}
                  <div className="space-y-2">
                    <label
                      htmlFor="outlook-client-id"
                      className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500"
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <KeyRound className="h-3 w-3" />
                        Microsoft Client ID
                      </span>
                      <span className="font-mono text-[10px] normal-case text-zinc-600">
                        common tenant
                      </span>
                    </label>
                    <input
                      id="outlook-client-id"
                      type="text"
                      value={clientId}
                      disabled={isStartingAuth || isWaitingForAuth}
                      onChange={(e) => setClientId(e.target.value)}
                      placeholder="e46a17ff-4d6e-43af-a813-a01e7edaae59"
                      className="w-full rounded-xl border border-white/10 bg-zinc-900/70 px-3.5 py-2.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-600 transition-colors focus:border-white/25 focus:outline-none disabled:opacity-60"
                    />
                  </div>

                  {/* Device Code Kartı veya Bağlan Butonu */}
                  <AnimatePresence mode="wait">
                    {deviceFlow?.status === "pending" && deviceFlow.user_code ? (
                      <motion.div
                        key="device-code-card"
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -6 }}
                        transition={{ duration: 0.22 }}
                        className="space-y-3.5 rounded-2xl border border-indigo-400/25 bg-indigo-500/[0.06] p-4"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-medium text-indigo-200">
                            1. Kodu kopyalayın
                          </span>
                          <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-indigo-300/80">
                            <Loader2 className="h-3 w-3 animate-spin" />
                            Onay bekleniyor...
                          </span>
                        </div>

                        <div className="flex items-center justify-between gap-3 rounded-xl border border-white/15 bg-black/45 px-4 py-3">
                          <span className="font-mono text-xl font-semibold tracking-[0.22em] text-white">
                            {deviceFlow.user_code}
                          </span>
                          <button
                            type="button"
                            onClick={() => void handleCopyCode()}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/[0.06] px-3 py-1.5 text-xs font-medium text-zinc-100 transition-colors hover:bg-white/[0.12]"
                          >
                            {copiedCode ? (
                              <>
                                <Check className="h-3.5 w-3.5 text-emerald-400" />
                                <span className="text-emerald-300">
                                  Kopyalandı
                                </span>
                              </>
                            ) : (
                              <>
                                <Copy className="h-3.5 w-3.5" />
                                <span>Kopyala</span>
                              </>
                            )}
                          </button>
                        </div>

                        <div className="space-y-2">
                          <p className="text-[11px] font-medium text-indigo-200">
                            2. Microsoft giriş sayfasında kodu onaylayın
                          </p>
                          <a
                            href={
                              deviceFlow.verification_uri ||
                              "https://microsoft.com/devicelogin"
                            }
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99]"
                          >
                            <span>microsoft.com/devicelogin Sayfasını Aç</span>
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        </div>

                        <p className="text-[11px] leading-relaxed text-zinc-400">
                          Giriş işlemini tamamladığınızda bu pencere otomatik
                          olarak güncellenir ve token yerel önbelleğe kaydedilir.
                        </p>
                      </motion.div>
                    ) : (
                      <motion.div
                        key="connect-cta"
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -6 }}
                        className="space-y-2.5"
                      >
                        <button
                          type="button"
                          disabled={isStartingAuth}
                          onClick={() => void handleStartAuth()}
                          className="flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
                        >
                          {isStartingAuth ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin" />
                              <span>Device Code alınıyor...</span>
                            </>
                          ) : (
                            <>
                              <Inbox className="h-4 w-4" />
                              <span>Microsoft ile Bağlan</span>
                            </>
                          )}
                        </button>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </>
              ) : (
                <>
                  {/* Bağlı Hesap Özeti */}
                  <div className="flex items-center justify-between gap-3 rounded-xl border border-emerald-500/20 bg-emerald-500/[0.06] px-4 py-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                      <div className="min-w-0">
                        <p className="truncate text-xs font-semibold text-zinc-100">
                          {outlookStatus?.account_name || "Microsoft Hesabı"}
                        </p>
                        <p className="truncate font-mono text-[11px] text-emerald-300/85">
                          {outlookStatus?.account_username || "Oturum aktif"}
                        </p>
                      </div>
                    </div>
                    <span className="shrink-0 rounded-md border border-emerald-500/25 bg-black/30 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                      Önbellekli
                    </span>
                  </div>

                  {/* Mail Sayısı Seçici */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        Çekilecek Son E-posta Sayısı
                      </p>
                      <span className="font-mono text-[10px] text-zinc-500">
                        /me/messages
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                      {SYNC_LIMIT_OPTIONS.map((limit) => {
                        const active = selectedLimit === limit;
                        return (
                          <button
                            key={limit}
                            type="button"
                            disabled={isSyncing}
                            onClick={() => setSelectedLimit(limit)}
                            className={`relative rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                              active
                                ? "text-zinc-950"
                                : "text-zinc-400 hover:text-zinc-200"
                            }`}
                          >
                            {active && (
                              <motion.span
                                layoutId="outlook-limit-pill"
                                transition={{
                                  type: "spring",
                                  stiffness: 420,
                                  damping: 32,
                                }}
                                className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                              />
                            )}
                            <span className="relative z-10">
                              {limit === 0 ? "Tümü (Sınırsız)" : `Son ${limit} mail`}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Kategori Seçici */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        Kategori Etiketi
                      </p>
                      <span className="font-mono text-[10px] text-zinc-500">
                        source_type: outlook
                      </span>
                    </div>
                    <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                      {DEFAULT_CATEGORIES.map((category) => {
                        const active = selectedCategory === category;
                        return (
                          <button
                            key={category}
                            type="button"
                            disabled={isSyncing}
                            onClick={() => setSelectedCategory(category)}
                            className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                              active
                                ? "text-zinc-950"
                                : "text-zinc-400 hover:text-zinc-200"
                            }`}
                          >
                            {active && (
                              <motion.span
                                layoutId="outlook-category-pill"
                                transition={{
                                  type: "spring",
                                  stiffness: 420,
                                  damping: 32,
                                }}
                                className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                              />
                            )}
                            <span className="relative z-10">
                              {CATEGORY_LABELS[category] ?? category}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Senkronize Et + İlerleme */}
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleSync()}
                      className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
                    >
                      {jobRunning || startingJob ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          <span>Mailler çekilip indeksleniyor...</span>
                        </>
                      ) : (
                        <>
                          <RefreshCw className="h-3.5 w-3.5" />
                          <span>Mailleri Senkronize Et</span>
                        </>
                      )}
                    </button>

                    {jobRunning && outlookJob?.job_id && (
                      <button
                        type="button"
                        onClick={() =>
                          void cancelSyncJob(outlookJob.job_id).then(setOutlookJob)
                        }
                        className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/30 bg-rose-500/15 px-3.5 py-2.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                      >
                        <Square className="h-3.5 w-3.5" />
                        <span>Durdur</span>
                      </button>
                    )}
                  </div>

                  {outlookJob && <SyncJobProgressCard job={outlookJob} />}
                </>
              )}

              {/* Yerel Gizlilik Bilgisi */}
              <div className="flex items-start gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 text-[11px] leading-relaxed text-zinc-400">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                <p>
                  Oturum token&apos;ı yalnızca cihazınızdaki{" "}
                  <code className="rounded bg-black/40 px-1 py-0.5 font-mono text-[10px] text-zinc-300">
                    ./data/outlook/token_cache.bin
                  </code>{" "}
                  dosyasında saklanır; e-postalar yerel Ollama + ChromaDB ile
                  işlenir.
                </p>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

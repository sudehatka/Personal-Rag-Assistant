"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  CheckCircle2,
  Cloud,
  ExternalLink,
  Loader2,
  Lock,
  LogOut,
  Mail,
  RefreshCw,
  Search,
  ShieldCheck,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  cancelSyncJob,
  fetchGoogleStatus,
  fetchSyncJob,
  startGoogleAuth,
  startSyncJob,
} from "@/lib/api";
import {
  DEFAULT_CATEGORIES,
  type GoogleDisconnectRequest,
  type GoogleDisconnectResponse,
  type GoogleStatusResponse,
  type SyncJobState,
} from "@/lib/types";
import { SyncJobProgressCard } from "./SyncJobProgressCard";

export type GoogleModalTab = "gmail" | "google_drive";

interface GoogleConnectModalProps {
  open: boolean;
  initialTab: GoogleModalTab;
  googleStatus: GoogleStatusResponse | null;
  isSyncingGmail: boolean;
  isSyncingDrive: boolean;
  isDisconnecting: boolean;
  onClose: () => void;
  onStatusChange: (status: GoogleStatusResponse) => void;
  onRefreshSources?: () => void;
  onDisconnect: (
    payload: GoogleDisconnectRequest
  ) => Promise<GoogleDisconnectResponse | null>;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const GMAIL_LIMIT_OPTIONS = [0, 50, 200] as const;
const DRIVE_LIMIT_OPTIONS = [0, 50, 200] as const;

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

export function GoogleConnectModal({
  open,
  initialTab,
  googleStatus,
  isSyncingGmail,
  isSyncingDrive,
  isDisconnecting,
  onClose,
  onStatusChange,
  onRefreshSources,
  onDisconnect,
  onNotify,
}: GoogleConnectModalProps) {
  const [activeTab, setActiveTab] = useState<GoogleModalTab>(initialTab);

  // OAuth durumları
  const [requestGmailScope, setRequestGmailScope] = useState(true);
  const [requestDriveScope, setRequestDriveScope] = useState(true);
  const [isStartingAuth, setIsStartingAuth] = useState(false);
  const [pendingAuthUrl, setPendingAuthUrl] = useState<string | null>(null);

  // Gmail ayarları (tüm mailler ve bildirimler + gizlilik maskelemesi açık)
  const [gmailLimit, setGmailLimit] = useState<number>(0);
  const [gmailCategory, setGmailCategory] = useState<string>("kişisel");
  const [gmailQuery, setGmailQuery] = useState<string>("");
  const [excludePromotions, setExcludePromotions] = useState<boolean>(false);
  const [excludeSecurityEmails, setExcludeSecurityEmails] =
    useState<boolean>(false);
  const [gmailRedactPii, setGmailRedactPii] = useState<boolean>(true);
  const [gmailJob, setGmailJob] = useState<SyncJobState | null>(null);
  const [startingGmailJob, setStartingGmailJob] = useState(false);

  // Google Drive ayarları (tüm dosyalar + paylaşılanlar + gizlilik maskelemesi açık)
  const [driveLimit, setDriveLimit] = useState<number>(0);
  const [driveCategory, setDriveCategory] = useState<string>("iş");
  const [driveQuery, setDriveQuery] = useState<string>("");
  const [onlyOwnedFiles, setOnlyOwnedFiles] = useState<boolean>(false);
  const [driveRedactPii, setDriveRedactPii] = useState<boolean>(true);
  const [driveJob, setDriveJob] = useState<SyncJobState | null>(null);
  const [startingDriveJob, setStartingDriveJob] = useState(false);

  // Bağlantı kesme / yerel temizlik paneli
  const [showDisconnectPanel, setShowDisconnectPanel] = useState(false);
  const [purgeGmailData, setPurgeGmailData] = useState(false);
  const [purgeDriveData, setPurgeDriveData] = useState(false);

  const gmailJobRunning = Boolean(
    gmailJob && (gmailJob.status === "queued" || gmailJob.status === "running")
  );
  const driveJobRunning = Boolean(
    driveJob && (driveJob.status === "queued" || driveJob.status === "running")
  );
  const isBusy =
    isSyncingGmail ||
    isSyncingDrive ||
    isDisconnecting ||
    startingGmailJob ||
    startingDriveJob ||
    gmailJobRunning ||
    driveJobRunning;
  const isConnected = Boolean(googleStatus?.connected);
  const credsConfigured = googleStatus?.credentials_configured ?? true;
  const gmailAuthorized = Boolean(googleStatus?.gmail_authorized);
  const driveAuthorized = Boolean(googleStatus?.drive_authorized);
  const isWaitingForAuth = Boolean(
    pendingAuthUrl || googleStatus?.auth_in_progress
  );

  // Modal açıldığında sekme ve güncel durumu senkronla
  useEffect(() => {
    if (!open) return;
    setActiveTab(initialTab);
    setShowDisconnectPanel(false);
    let active = true;
    void fetchGoogleStatus()
      .then((status) => {
        if (!active) return;
        onStatusChange(status);
        if (status.connected) {
          setPendingAuthUrl(null);
        }
      })
      .catch(() => {
        // Backend kapalıysa mevcut durumu koru
      });
    return () => {
      active = false;
    };
  }, [open, initialTab, onStatusChange]);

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

  // Google OAuth tarayıcı onayı beklenirken 2.5 sn aralıkla yokla
  useEffect(() => {
    if (!open || !isWaitingForAuth) return;

    const timer = setInterval(() => {
      void fetchGoogleStatus()
        .then((status) => {
          onStatusChange(status);
          const wantedGmail = !requestGmailScope || status.gmail_authorized;
          const wantedDrive = !requestDriveScope || status.drive_authorized;
          if (status.connected && wantedGmail && wantedDrive && !status.auth_in_progress) {
            setPendingAuthUrl(null);
            onNotify({
              variant: "success",
              title: "Google bağlantısı kuruldu",
              description: status.account_email
                ? `${status.account_email} salt-okunur izinlerle yerel önbelleğe kaydedildi.`
                : "Google hesabınız salt-okunur izinlerle doğrulandı.",
            });
          } else if (!status.auth_in_progress && status.error) {
            setPendingAuthUrl(null);
            onNotify({
              variant: "error",
              title: "Google yetkilendirmesi tamamlanamadı",
              description: status.error,
            });
          }
        })
        .catch(() => {
          // Geçici ağ hatalarında sonraki yoklamayı bekle
        });
    }, 2500);

    return () => clearInterval(timer);
  }, [
    open,
    isWaitingForAuth,
    requestGmailScope,
    requestDriveScope,
    onStatusChange,
    onNotify,
  ]);

  const handleStartOAuth = async (
    includeGmail: boolean = requestGmailScope,
    includeDrive: boolean = requestDriveScope
  ) => {
    if (!includeGmail && !includeDrive) {
      onNotify({
        variant: "warning",
        title: "En az bir servis seçin",
        description: "Gmail veya Google Drive salt-okunur izninden en az birini işaretleyin.",
      });
      return;
    }

    setIsStartingAuth(true);
    try {
      const response = await startGoogleAuth(includeGmail, includeDrive);
      if (response.status === "already_connected") {
        setPendingAuthUrl(null);
        const fresh = await fetchGoogleStatus();
        onStatusChange(fresh);
        onNotify({
          variant: "success",
          title: "Google izinleri zaten aktif",
          description: response.message,
        });
      } else if (response.auth_url) {
        setPendingAuthUrl(response.auth_url);
        window.open(response.auth_url, "_blank", "noopener,noreferrer");
        onNotify({
          variant: "info",
          title: "Google onay penceresi açıldı",
          description:
            "Tarayıcıda salt-okunur izinleri onayladığınızda bu ekran otomatik güncellenir.",
        });
      }
    } catch (err) {
      const detail =
        err instanceof ApiError
          ? err.message
          : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
      onNotify({
        variant: "error",
        title: "Google yetkilendirmesi başlatılamadı",
        description: detail,
      });
    } finally {
      setIsStartingAuth(false);
    }
  };

  // Aktif arka plan Gmail/Drive işlerini 1.2 sn aralıkla yokla
  useEffect(() => {
    if (!open || (!gmailJobRunning && !driveJobRunning)) return;
    const timer = setInterval(() => {
      if (gmailJobRunning && gmailJob?.job_id) {
        void fetchSyncJob(gmailJob.job_id)
          .then((next) => {
            setGmailJob(next);
            if (next.status === "completed") {
              onRefreshSources?.();
              onNotify({
                variant: next.indexed > 0 ? "success" : "info",
                title:
                  next.indexed > 0
                    ? `${next.indexed} Gmail e-postası indekslendi`
                    : "Gmail senkronizasyonu tamamlandı",
                description: next.message,
              });
            } else if (next.status === "failed") {
              onNotify({
                variant: "error",
                title: "Gmail senkronizasyonu başarısız",
                description: next.error ?? next.message,
              });
            }
          })
          .catch(() => {});
      }
      if (driveJobRunning && driveJob?.job_id) {
        void fetchSyncJob(driveJob.job_id)
          .then((next) => {
            setDriveJob(next);
            if (next.status === "completed") {
              onRefreshSources?.();
              onNotify({
                variant: next.indexed > 0 ? "success" : "info",
                title:
                  next.indexed > 0
                    ? `${next.indexed} Google Drive belgesi indekslendi`
                    : "Drive senkronizasyonu tamamlandı",
                description: next.message,
              });
            } else if (next.status === "failed") {
              onNotify({
                variant: "error",
                title: "Google Drive senkronizasyonu başarısız",
                description: next.error ?? next.message,
              });
            }
          })
          .catch(() => {});
      }
    }, 1200);
    return () => clearInterval(timer);
  }, [
    open,
    gmailJobRunning,
    driveJobRunning,
    gmailJob?.job_id,
    driveJob?.job_id,
    onRefreshSources,
    onNotify,
  ]);

  const handleSyncGmail = async () => {
    setStartingGmailJob(true);
    try {
      const job = await startSyncJob({
        source: "gmail",
        limit: gmailLimit,
        category: gmailCategory,
        query: gmailQuery.trim() || null,
        exclude_promotions: excludePromotions,
        exclude_security_emails: excludeSecurityEmails,
        redact_pii: gmailRedactPii,
      });
      setGmailJob(job);
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Gmail senkronizasyonu başlatılamadı",
        description:
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`,
      });
    } finally {
      setStartingGmailJob(false);
    }
  };

  const handleSyncDrive = async () => {
    setStartingDriveJob(true);
    try {
      const job = await startSyncJob({
        source: "google_drive",
        limit: driveLimit,
        category: driveCategory,
        query: driveQuery.trim() || null,
        only_owned: onlyOwnedFiles,
        redact_pii: driveRedactPii,
      });
      setDriveJob(job);
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Google Drive senkronizasyonu başlatılamadı",
        description:
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`,
      });
    } finally {
      setStartingDriveJob(false);
    }
  };

  const handleConfirmDisconnect = async () => {
    const res = await onDisconnect({
      revoke_remote: true,
      purge_gmail_data: purgeGmailData,
      purge_drive_data: purgeDriveData,
    });
    if (res) {
      setPendingAuthUrl(null);
      setGmailJob(null);
      setDriveJob(null);
      setShowDisconnectPanel(false);
      setPurgeGmailData(false);
      setPurgeDriveData(false);
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="google-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          {/* Arka Plan Karartma */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => !isBusy && onClose()}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          {/* Modal Kartı */}
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Üst Başlık */}
            <div className="flex items-start justify-between gap-4 border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <div
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border ${
                    activeTab === "gmail"
                      ? "border-rose-400/25 bg-rose-500/10 text-rose-300"
                      : "border-amber-400/25 bg-amber-500/10 text-amber-300"
                  }`}
                >
                  {activeTab === "gmail" ? (
                    <Mail className="h-5 w-5" />
                  ) : (
                    <Cloud className="h-5 w-5" />
                  )}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2
                      id="google-modal-title"
                      className="text-sm font-semibold tracking-tight text-zinc-100"
                    >
                      Google · Gmail &amp; Drive
                    </h2>
                    {isConnected ? (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                        Bağlı
                      </span>
                    ) : (
                      <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] font-medium text-zinc-400">
                        Güvenli bağlantı
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    Yalnızca okuma izniyle bağlanır; kişisel bilgilerin gizlenir.
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={isBusy}
                onClick={onClose}
                aria-label="Modalı kapat"
                className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Kaydırılabilir İçerik */}
            <div className="space-y-4 overflow-y-auto px-5 py-5">
              {!credsConfigured ? (
                <div className="flex items-start gap-3 rounded-xl border border-rose-500/25 bg-rose-500/[0.07] p-4 text-xs text-rose-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <div className="space-y-1">
                    <p className="font-semibold">
                      Google credentials.json bulunamadı
                    </p>
                    <p className="leading-relaxed text-rose-200/80">
                      Google Cloud Console&apos;dan Masaüstü Uygulaması OAuth
                      JSON dosyasını{" "}
                      <code className="rounded bg-black/40 px-1 py-0.5 font-mono text-[10px]">
                        backend/credentials.json
                      </code>{" "}
                      konumuna yerleştirin.
                    </p>
                  </div>
                </div>
              ) : !isConnected ? (
                <>
                  {/* Salt-okunur kapsam seçimi */}
                  <div className="space-y-2">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                      Talep Edilecek Salt-Okunur İzinler
                    </p>
                    <div className="space-y-2">
                      <PrivacyToggleRow
                        checked={requestGmailScope}
                        disabled={isStartingAuth || isWaitingForAuth}
                        onChange={setRequestGmailScope}
                        title="Gmail (gmail.readonly)"
                        description="Yalnızca e-postaları okur; gönderme, silme veya etiket değiştirme yetkisi istemez."
                      />
                      <PrivacyToggleRow
                        checked={requestDriveScope}
                        disabled={isStartingAuth || isWaitingForAuth}
                        onChange={setRequestDriveScope}
                        title="Google Drive (drive.readonly)"
                        description="Docs, Sheets, Slides, PDF ve DOCX dosyalarını diske yazmadan yalnızca RAM'de okur."
                      />
                    </div>
                  </div>

                  {/* OAuth başlatma veya bekleme kartı */}
                  {pendingAuthUrl ? (
                    <div className="space-y-3 rounded-2xl border border-emerald-500/25 bg-emerald-500/[0.05] p-4">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-emerald-200">
                          Google onayı bekleniyor
                        </span>
                        <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-emerald-300/80">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          Dinleniyor...
                        </span>
                      </div>
                      <p className="text-[11px] leading-relaxed text-zinc-400">
                        Açılan sekmede Google hesabınızla salt-okunur izinleri
                        onayladığınızda bu pencere otomatik olarak bağlanacaktır.
                      </p>
                      <a
                        href={pendingAuthUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white"
                      >
                        <span>Google Onay Sayfasını Tekrar Aç</span>
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    </div>
                  ) : (
                    <button
                      type="button"
                      disabled={isStartingAuth}
                      onClick={() => void handleStartOAuth()}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
                    >
                      {isStartingAuth ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          <span>PKCE yetkilendirme hazırlanıyor...</span>
                        </>
                      ) : (
                        <>
                          <Lock className="h-3.5 w-3.5" />
                          <span>Google ile Güvenli Bağlan</span>
                        </>
                      )}
                    </button>
                  )}
                </>
              ) : (
                <>
                  {/* Bağlı Google Hesabı Özeti */}
                  <div className="flex items-center justify-between gap-3 rounded-xl border border-emerald-500/20 bg-emerald-500/[0.06] px-4 py-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                      <div className="min-w-0">
                        <p className="truncate text-xs font-semibold text-zinc-100">
                          {googleStatus?.account_name || "Google Hesabı"}
                        </p>
                        <p className="truncate font-mono text-[11px] text-emerald-300/85">
                          {googleStatus?.account_email || "Salt-okunur oturum aktif"}
                        </p>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {gmailAuthorized && (
                        <span className="rounded-md border border-rose-400/25 bg-rose-500/10 px-1.5 py-0.5 font-mono text-[10px] text-rose-200">
                          Gmail
                        </span>
                      )}
                      {driveAuthorized && (
                        <span className="rounded-md border border-amber-400/25 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                          Drive
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Gmail / Google Drive Sekme Seçici */}
                  <div className="grid grid-cols-2 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                    {(
                      [
                        { id: "gmail", label: "Gmail E-postaları", icon: Mail },
                        {
                          id: "google_drive",
                          label: "Google Drive",
                          icon: Cloud,
                        },
                      ] as const
                    ).map((tab) => {
                      const TabIcon = tab.icon;
                      const active = activeTab === tab.id;
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          disabled={isBusy}
                          onClick={() => setActiveTab(tab.id)}
                          className={`relative flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                            active
                              ? "text-zinc-950"
                              : "text-zinc-400 hover:text-zinc-200"
                          }`}
                        >
                          {active && (
                            <motion.span
                              layoutId="google-tab-pill"
                              transition={{
                                type: "spring",
                                stiffness: 420,
                                damping: 32,
                              }}
                              className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                            />
                          )}
                          <TabIcon className="relative z-10 h-3.5 w-3.5" />
                          <span className="relative z-10">{tab.label}</span>
                        </button>
                      );
                    })}
                  </div>

                  {/* Sekme İçeriği */}
                  {activeTab === "gmail" ? (
                    !gmailAuthorized ? (
                      <div className="space-y-3 rounded-xl border border-amber-400/25 bg-amber-500/[0.06] p-4 text-xs text-amber-200">
                        <p>
                          Mevcut oturumda salt-okunur{" "}
                          <code className="font-mono">gmail.readonly</code> izni
                          bulunmuyor.
                        </p>
                        <button
                          type="button"
                          disabled={isStartingAuth}
                          onClick={() =>
                            void handleStartOAuth(true, driveAuthorized)
                          }
                          className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-white"
                        >
                          <Lock className="h-3.5 w-3.5" />
                          <span>Gmail Okuma İznini Ekle</span>
                        </button>
                      </div>
                    ) : (
                      <div className="space-y-3.5">
                        {/* Mail Sayısı */}
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between">
                            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                              Çekilecek Son E-posta Sayısı
                            </p>
                            <span className="font-mono text-[10px] text-zinc-500">
                              spam ve çöp hariç
                            </span>
                          </div>
                          <div className="grid grid-cols-3 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                            {GMAIL_LIMIT_OPTIONS.map((limit) => {
                              const active = gmailLimit === limit;
                              return (
                                <button
                                  key={limit}
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setGmailLimit(limit)}
                                  className={`relative rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                                    active
                                      ? "text-zinc-950"
                                      : "text-zinc-400 hover:text-zinc-200"
                                  }`}
                                >
                                  {active && (
                                    <motion.span
                                      layoutId="gmail-limit-pill"
                                      transition={{
                                        type: "spring",
                                        stiffness: 420,
                                        damping: 32,
                                      }}
                                      className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                                    />
                                  )}
                                  <span className="relative z-10">
                                    {limit === 0
                                      ? "Tümü (Sınırsız)"
                                      : `Son ${limit} mail`}
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        </div>

                        {/* Kategori */}
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between">
                            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                              Kategori Etiketi
                            </p>
                            <span className="font-mono text-[10px] text-zinc-500">
                              Gmail
                            </span>
                          </div>
                          <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                            {DEFAULT_CATEGORIES.map((category) => {
                              const active = gmailCategory === category;
                              return (
                                <button
                                  key={category}
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setGmailCategory(category)}
                                  className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                                    active
                                      ? "text-zinc-950"
                                      : "text-zinc-400 hover:text-zinc-200"
                                  }`}
                                >
                                  {active && (
                                    <motion.span
                                      layoutId="gmail-category-pill"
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

                        {/* Opsiyonel Gmail arama filtresi */}
                        <div className="space-y-1.5">
                          <label
                            htmlFor="gmail-query-input"
                            className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500"
                          >
                            <Search className="h-3 w-3" />
                            Seçici Filtre (Opsiyonel)
                          </label>
                          <input
                            id="gmail-query-input"
                            type="text"
                            value={gmailQuery}
                            disabled={isBusy}
                            onChange={(e) => setGmailQuery(e.target.value)}
                            placeholder="Örn: label:INBOX veya from:hocam@uni.edu"
                            className="w-full rounded-xl border border-white/10 bg-zinc-900/70 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-white/25 focus:outline-none disabled:opacity-60"
                          />
                        </div>

                        {/* Gizlilik Kalkanı */}
                        <div className="space-y-2 rounded-xl border border-emerald-500/15 bg-emerald-500/[0.03] p-3">
                          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-300/90">
                            <ShieldCheck className="h-3.5 w-3.5" />
                            Gizlilik Filtreleri
                          </div>
                          <PrivacyToggleRow
                            checked={gmailRedactPii}
                            disabled={isBusy}
                            onChange={setGmailRedactPii}
                            title="Kişisel bilgileri gizle"
                            description="TC kimlik, IBAN, kart numarası ve şifreler otomatik gizlenir."
                            compact
                          />
                          <PrivacyToggleRow
                            checked={excludeSecurityEmails}
                            disabled={isBusy}
                            onChange={setExcludeSecurityEmails}
                            title="Doğrulama kodu e-postalarını atla"
                            description="Doğrulama kodları ve şifre sıfırlama bağlantıları kaydedilmez."
                            compact
                          />
                          <PrivacyToggleRow
                            checked={excludePromotions}
                            disabled={isBusy}
                            onChange={setExcludePromotions}
                            title="Tanıtım ve sosyal e-postaları atla"
                            description="Pazarlama ve sosyal ağ bildirimlerini dışarıda bırak."
                            compact
                          />
                        </div>

                        {/* Senkronize Et + İlerleme */}
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleSyncGmail()}
                            className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
                          >
                            {gmailJobRunning || startingGmailJob ? (
                              <>
                                <Loader2 className="h-4 w-4 animate-spin" />
                                <span>Gmail taranıp indeksleniyor...</span>
                              </>
                            ) : (
                              <>
                                <RefreshCw className="h-3.5 w-3.5" />
                                <span>Gmail E-postalarını Senkronize Et</span>
                              </>
                            )}
                          </button>

                          {gmailJobRunning && gmailJob?.job_id && (
                            <button
                              type="button"
                              onClick={() =>
                                void cancelSyncJob(gmailJob.job_id).then(setGmailJob)
                              }
                              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/30 bg-rose-500/15 px-3.5 py-2.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                            >
                              <Square className="h-3.5 w-3.5" />
                              <span>Durdur</span>
                            </button>
                          )}
                        </div>

                        {gmailJob && <SyncJobProgressCard job={gmailJob} />}
                      </div>
                    )
                  ) : !driveAuthorized ? (
                    <div className="space-y-3 rounded-xl border border-amber-400/25 bg-amber-500/[0.06] p-4 text-xs text-amber-200">
                      <p>
                        Mevcut oturumda salt-okunur{" "}
                        <code className="font-mono">drive.readonly</code> izni
                        bulunmuyor.
                      </p>
                      <button
                        type="button"
                        disabled={isStartingAuth}
                        onClick={() =>
                          void handleStartOAuth(gmailAuthorized, true)
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-white"
                      >
                        <Lock className="h-3.5 w-3.5" />
                        <span>Google Drive Okuma İznini Ekle</span>
                      </button>
                    </div>
                  ) : (
                    <div className="space-y-3.5">
                      {/* Belge Sayısı */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between">
                          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                            Çekilecek Güncel Belge Sayısı
                          </p>
                          <span className="font-mono text-[10px] text-zinc-500">
                            Docs · Sheets · PDF · Word
                          </span>
                        </div>
                        <div className="grid grid-cols-3 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                          {DRIVE_LIMIT_OPTIONS.map((limit) => {
                            const active = driveLimit === limit;
                            return (
                              <button
                                key={limit}
                                type="button"
                                disabled={isBusy}
                                onClick={() => setDriveLimit(limit)}
                                className={`relative rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                                  active
                                    ? "text-zinc-950"
                                    : "text-zinc-400 hover:text-zinc-200"
                                }`}
                              >
                                {active && (
                                  <motion.span
                                    layoutId="drive-limit-pill"
                                    transition={{
                                      type: "spring",
                                      stiffness: 420,
                                      damping: 32,
                                    }}
                                    className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                                  />
                                )}
                                <span className="relative z-10">
                                  {limit === 0
                                    ? "Tümü (Sınırsız)"
                                    : `Son ${limit} belge`}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      {/* Kategori */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between">
                          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                            Kategori Etiketi
                          </p>
                          <span className="font-mono text-[10px] text-zinc-500">
                            Google Drive
                          </span>
                        </div>
                        <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                          {DEFAULT_CATEGORIES.map((category) => {
                            const active = driveCategory === category;
                            return (
                              <button
                                key={category}
                                type="button"
                                disabled={isBusy}
                                onClick={() => setDriveCategory(category)}
                                className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                                  active
                                    ? "text-zinc-950"
                                    : "text-zinc-400 hover:text-zinc-200"
                                }`}
                              >
                                {active && (
                                  <motion.span
                                    layoutId="drive-category-pill"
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

                      {/* Dosya adı filtresi */}
                      <div className="space-y-1.5">
                        <label
                          htmlFor="drive-query-input"
                          className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500"
                        >
                          <Search className="h-3 w-3" />
                          Dosya Adı Filtresi (Opsiyonel)
                        </label>
                        <input
                          id="drive-query-input"
                          type="text"
                          value={driveQuery}
                          disabled={isBusy}
                          onChange={(e) => setDriveQuery(e.target.value)}
                          placeholder="Örn: Ders Notları, Sunum veya Rapor"
                          className="w-full rounded-xl border border-white/10 bg-zinc-900/70 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-white/25 focus:outline-none disabled:opacity-60"
                        />
                      </div>

                      {/* Gizlilik Kalkanı */}
                      <div className="space-y-2 rounded-xl border border-emerald-500/15 bg-emerald-500/[0.03] p-3">
                        <div className="flex items-center justify-between">
                          <span className="inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-300/90">
                            <ShieldCheck className="h-3.5 w-3.5" />
                            Gizlilik Filtreleri
                          </span>
                          <span className="font-mono text-[10px] text-emerald-300/70">
                            Dosyalar bilgisayarına kaydedilmez
                          </span>
                        </div>
                        <PrivacyToggleRow
                          checked={onlyOwnedFiles}
                          disabled={isBusy}
                          onChange={setOnlyOwnedFiles}
                          title="Yalnızca Bana Ait Dosyalar"
                          description="Başkalarının sizinle paylaştığı dosyaları dışarıda bırak ('me' in owners)."
                          compact
                        />
                        <PrivacyToggleRow
                          checked={driveRedactPii}
                          disabled={isBusy}
                          onChange={setDriveRedactPii}
                          title="Kişisel bilgileri gizle"
                          description="TC kimlik, IBAN, kart numarası ve şifreler otomatik gizlenir."
                          compact
                        />
                      </div>

                      {/* Senkronize Et + İlerleme */}
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleSyncDrive()}
                          className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-zinc-100 px-4 py-2.5 text-xs font-semibold text-zinc-950 transition-all hover:bg-white active:scale-[0.99] disabled:opacity-60"
                        >
                          {driveJobRunning || startingDriveJob ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin" />
                              <span>Drive belgeleri RAM&apos;de ayrıştırılıyor...</span>
                            </>
                          ) : (
                            <>
                              <RefreshCw className="h-3.5 w-3.5" />
                              <span>Google Drive Belgelerini Senkronize Et</span>
                            </>
                          )}
                        </button>

                        {driveJobRunning && driveJob?.job_id && (
                          <button
                            type="button"
                            onClick={() =>
                              void cancelSyncJob(driveJob.job_id).then(setDriveJob)
                            }
                            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/30 bg-rose-500/15 px-3.5 py-2.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                          >
                            <Square className="h-3.5 w-3.5" />
                            <span>Durdur</span>
                          </button>
                        )}
                      </div>

                      {driveJob && <SyncJobProgressCard job={driveJob} />}
                    </div>
                  )}

                  {/* Bağlantıyı Kes ve Gizlilik Temizliği */}
                  <div className="border-t border-white/[0.08] pt-3">
                    {!showDisconnectPanel ? (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => setShowDisconnectPanel(true)}
                        className="inline-flex items-center gap-1.5 text-[11px] font-medium text-zinc-400 transition-colors hover:text-rose-300 disabled:opacity-50"
                      >
                        <LogOut className="h-3.5 w-3.5" />
                        <span>Google bağlantısını kes / verileri temizle</span>
                      </button>
                    ) : (
                      <div className="space-y-2.5 rounded-xl border border-rose-500/25 bg-rose-500/[0.05] p-3.5">
                        <p className="text-xs font-semibold text-rose-200">
                          Google Oturumunu İptal Et
                        </p>
                        <p className="text-[11px] leading-relaxed text-zinc-400">
                          Token Google sunucusundan iptal edilir ve yerel{" "}
                          <code className="font-mono text-zinc-300">
                            token.json
                          </code>{" "}
                          silinir. İsterseniz indekslenmiş vektörleri de
                          temizleyebilirsiniz:
                        </p>
                        <div className="space-y-1.5">
                          <label className="flex cursor-pointer items-center gap-2 text-[11px] text-zinc-300">
                            <input
                              type="checkbox"
                              checked={purgeGmailData}
                              disabled={isBusy}
                              onChange={(e) =>
                                setPurgeGmailData(e.target.checked)
                              }
                              className="h-3.5 w-3.5 rounded border-white/20 bg-zinc-900 accent-rose-500"
                            />
                            <span>
                              ChromaDB&apos;deki tüm Gmail parçalarını sil
                            </span>
                          </label>
                          <label className="flex cursor-pointer items-center gap-2 text-[11px] text-zinc-300">
                            <input
                              type="checkbox"
                              checked={purgeDriveData}
                              disabled={isBusy}
                              onChange={(e) =>
                                setPurgeDriveData(e.target.checked)
                              }
                              className="h-3.5 w-3.5 rounded border-white/20 bg-zinc-900 accent-rose-500"
                            />
                            <span>
                              ChromaDB&apos;deki tüm Google Drive parçalarını sil
                            </span>
                          </label>
                        </div>
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleConfirmDisconnect()}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-500 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-rose-400 disabled:opacity-60"
                          >
                            {isDisconnecting ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                            <span>İptal Et ve Bağlantıyı Kes</span>
                          </button>
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => setShowDisconnectPanel(false)}
                            className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-zinc-400 hover:bg-white/[0.05] hover:text-zinc-200"
                          >
                            Vazgeç
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </>
              )}

              {/* Yerel Gizlilik Taahhüdü */}
              <div className="flex items-start gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 text-[11px] leading-relaxed text-zinc-400">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                <p>
                  OAuth token&apos;ı yalnızca cihazınızdaki{" "}
                  <code className="rounded bg-black/40 px-1 py-0.5 font-mono text-[10px] text-zinc-300">
                    ./data/google/token.json
                  </code>{" "}
                  dosyasında (Git dışı) saklanır. Tüm e-posta ve Drive içerikleri
                  3. parti bulut LLM&apos;lere gönderilmeden yerel Ollama +
                  ChromaDB ile işlenir.
                </p>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

function PrivacyToggleRow({
  checked,
  disabled,
  onChange,
  title,
  description,
  compact = false,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
  title: string;
  description: string;
  compact?: boolean;
}) {
  return (
    <label
      className={`flex cursor-pointer items-start gap-2.5 rounded-xl border transition-colors ${
        compact
          ? "border-white/[0.06] bg-black/25 px-2.5 py-2"
          : "border-white/10 bg-white/[0.025] px-3 py-2.5 hover:border-white/20"
      } ${disabled ? "cursor-not-allowed opacity-60" : ""}`}
    >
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

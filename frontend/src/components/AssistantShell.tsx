"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { X } from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  createPlannerTask,
  deleteChatSessionApi,
  deleteSource,
  disconnectGoogle,
  fetchChatSessions,
  fetchDesktopStatus,
  fetchGoogleStatus,
  fetchOutlookStatus,
  fetchSources,
  renameChatSessionApi,
  saveChatSessionApi,
  streamChatQuery,
  syncDesktopFolder,
  syncGmailEmails,
  syncGoogleDriveFiles,
  syncOutlookEmails,
  updateSourceCategory,
  uploadDocument,
  uploadLinkedInArchive,
} from "@/lib/api";
import {
  ALLOWED_EXTENSIONS,
  LINKEDIN_ALLOWED_EXTENSIONS,
  type ChatMessage,
  type DesktopStatusResponse,
  type DesktopSyncResponse,
  type GmailSyncRequest,
  type GmailSyncResponse,
  type GoogleDisconnectRequest,
  type GoogleDisconnectResponse,
  type GoogleDriveSyncRequest,
  type GoogleDriveSyncResponse,
  type GoogleStatusResponse,
  type OutlookStatusResponse,
  type OutlookSyncResponse,
  type SourcesResponse,
  type ToastItem,
} from "@/lib/types";
import {
  generateChatTitle,
  loadChatSessions,
  saveChatSessions,
  type ChatSession,
} from "@/lib/chatHistory";
import { TopStatusBar } from "./TopStatusBar";
import { Sidebar } from "./Sidebar";
import { ChatWorkspace } from "./ChatWorkspace";
import { ToastContainer } from "./ToastContainer";
import { DocumentsModal } from "./DocumentsModal";
import { DesktopSyncModal } from "./DesktopSyncModal";
import { LinkedInImportModal } from "./LinkedInImportModal";
import { OutlookConnectModal } from "./OutlookConnectModal";
import { PlannerPanel } from "./PlannerPanel";
import {
  GoogleConnectModal,
  type GoogleModalTab,
} from "./GoogleConnectModal";

function makeId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export function AssistantShell() {
  const [sourcesData, setSourcesData] = useState<SourcesResponse | null>(null);
  const [sourcesLoading, setSourcesLoading] = useState(false);

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sessionsLoaded, setSessionsLoaded] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [streamingState, setStreamingState] = useState<{
    sessionId: string;
    message: ChatMessage;
  } | null>(null);
  const [isSending, setIsSending] = useState(false);

  const [documentsModalOpen, setDocumentsModalOpen] = useState(false);
  const [updatingCategoryHash, setUpdatingCategoryHash] = useState<
    string | null
  >(null);
  const [deletingSourceHash, setDeletingSourceHash] = useState<string | null>(
    null
  );
  const [isUploading, setIsUploading] = useState(false);
  const [uploadingFilename, setUploadingFilename] = useState<string | null>(
    null
  );

  const [desktopStatus, setDesktopStatus] =
    useState<DesktopStatusResponse | null>(null);
  const [desktopModalOpen, setDesktopModalOpen] = useState(false);
  const [isSyncingDesktop, setIsSyncingDesktop] = useState(false);

  const [linkedInModalOpen, setLinkedInModalOpen] = useState(false);
  const [isUploadingLinkedIn, setIsUploadingLinkedIn] = useState(false);
  const [uploadingLinkedInFilename, setUploadingLinkedInFilename] = useState<
    string | null
  >(null);

  const [outlookStatus, setOutlookStatus] =
    useState<OutlookStatusResponse | null>(null);
  const [outlookModalOpen, setOutlookModalOpen] = useState(false);
  const [isSyncingOutlook, setIsSyncingOutlook] = useState(false);

  const [googleStatus, setGoogleStatus] =
    useState<GoogleStatusResponse | null>(null);
  const [googleModalOpen, setGoogleModalOpen] = useState(false);
  const [googleModalTab, setGoogleModalTab] =
    useState<GoogleModalTab>("gmail");
  const [isSyncingGmail, setIsSyncingGmail] = useState(false);
  const [isSyncingDrive, setIsSyncingDrive] = useState(false);
  const [isDisconnectingGoogle, setIsDisconnectingGoogle] = useState(false);

  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [selectedSourceType, setSelectedSourceType] = useState<string | null>(
    null
  );
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [plannerOpen, setPlannerOpen] = useState(false);
  const [desktopPlannerVisible, setDesktopPlannerVisible] = useState(true);
  const [plannerRefreshKey, setPlannerRefreshKey] = useState(0);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  // Kayıtlı sohbet geçmişini yerel diskten (/api/chats) yükle; yoksa eski localStorage'ı taşı
  useEffect(() => {
    let active = true;
    void fetchChatSessions()
      .then((diskSessions) => {
        if (!active) return;
        if (diskSessions.length > 0) {
          setSessions(diskSessions);
          saveChatSessions(diskSessions);
        } else {
          const localSessions = loadChatSessions();
          setSessions(localSessions);
          for (const s of localSessions) {
            void saveChatSessionApi(s).catch(() => {});
          }
        }
        setSessionsLoaded(true);
      })
      .catch(() => {
        if (!active) return;
        setSessions(loadChatSessions());
        setSessionsLoaded(true);
      });
    return () => {
      active = false;
    };
  }, []);

  // Sohbetler değiştikçe yerel depolamaya kaydet (akış sırasında yazarak arayüzü kasma)
  useEffect(() => {
    if (!sessionsLoaded || isSending) return;
    saveChatSessions(sessions);
    const active = sessions.find((s) => s.id === activeSessionId);
    if (active && active.messages.length > 0) {
      void saveChatSessionApi(active).catch(() => {});
    }
  }, [sessions, sessionsLoaded, isSending, activeSessionId]);

  const messages = useMemo(
    () => sessions.find((s) => s.id === activeSessionId)?.messages ?? [],
    [sessions, activeSessionId]
  );

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (toast: Omit<ToastItem, "id">) => {
      const id = makeId();
      setToasts((prev) => [...prev.slice(-3), { ...toast, id }]);
      setTimeout(() => {
        dismissToast(id);
      }, 5000);
    },
    [dismissToast]
  );

  const loadSources = useCallback(async () => {
    setSourcesLoading(true);
    try {
      const data = await fetchSources();
      setSourcesData(data);
    } catch {
      // Backend kapalıyken sessizce mevcut durumu koru
    } finally {
      setSourcesLoading(false);
    }
  }, []);

  const loadOutlookStatus = useCallback(async () => {
    try {
      const data = await fetchOutlookStatus();
      setOutlookStatus(data);
    } catch {
      // Backend kapalıyken mevcut durumu koru
    }
  }, []);

  const loadGoogleStatus = useCallback(async () => {
    try {
      const data = await fetchGoogleStatus();
      setGoogleStatus(data);
    } catch {
      // Backend kapalıyken mevcut durumu koru
    }
  }, []);

  const loadDesktopStatus = useCallback(async () => {
    try {
      const data = await fetchDesktopStatus();
      setDesktopStatus(data);
    } catch {
      // Backend kapalıyken mevcut durumu koru
    }
  }, []);

  useEffect(() => {
    void loadSources();
    void loadOutlookStatus();
    void loadGoogleStatus();
    void loadDesktopStatus();
  }, [loadSources, loadOutlookStatus, loadGoogleStatus, loadDesktopStatus]);

  // Masaüstüne yeni belge eklendiğinde sayfayı yenilemeden listeyi anında güncelle (SSE)
  useEffect(() => {
    if (typeof window === "undefined" || typeof EventSource === "undefined") {
      return;
    }
    const es = new EventSource(`${API_BASE_URL}/api/connectors/desktop/events`);
    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as {
          type?: string;
          filename?: string;
          category?: string;
        };
        if (data.type === "indexed" && data.filename) {
          void loadSources();
          void loadDesktopStatus();
          pushToast({
            variant: "success",
            title: "Masaüstünden eklendi",
            description: `${data.filename} otomatik olarak okundu.`,
          });
        }
      } catch {
        // Geçersiz olay formatını yoksay
      }
    };
    return () => {
      es.close();
    };
  }, [loadDesktopStatus, loadSources, pushToast]);

  const handleUploadFiles = useCallback(
    async (files: File[], category: string) => {
      setIsUploading(true);
      let indexedAny = false;

      try {
        for (const file of files) {
          const lower = file.name.toLowerCase();
          const validExt = ALLOWED_EXTENSIONS.some((ext) =>
            lower.endsWith(ext)
          );
          if (!validExt) {
            pushToast({
              variant: "error",
              title: `Desteklenmeyen dosya: ${file.name}`,
              description:
                "PDF, Word, Excel, PowerPoint, TXT, MD ve CSV dosyaları yüklenebilir.",
            });
            continue;
          }

          setUploadingFilename(file.name);
          try {
            const res = await uploadDocument(file, category);
            if (res.status === "indexed") {
              indexedAny = true;
              pushToast({
                variant: "success",
                title: `${res.filename} indekslendi`,
                description: `"${res.category}" kategorisinde eklendi.`,
              });
            } else {
              pushToast({
                variant: "warning",
                title: `Mükerrer dosya atlandı: ${res.filename}`,
                description: res.message,
              });
            }
          } catch (err) {
            const message =
              err instanceof ApiError
                ? err.message
                : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
            pushToast({
              variant: "error",
              title: `Yükleme başarısız: ${file.name}`,
              description: message,
            });
          }
        }
      } finally {
        setIsUploading(false);
        setUploadingFilename(null);
        if (indexedAny) {
          await loadSources();
        }
      }
    },
    [loadSources, pushToast]
  );

  const handleUploadLinkedIn = useCallback(
    async (files: File[], category: string): Promise<boolean> => {
      setIsUploadingLinkedIn(true);
      let indexedAny = false;
      let hadError = false;

      try {
        for (const file of files) {
          const lower = file.name.toLowerCase();
          const validExt = LINKEDIN_ALLOWED_EXTENSIONS.some((ext) =>
            lower.endsWith(ext)
          );
          if (!validExt) {
            hadError = true;
            pushToast({
              variant: "error",
              title: `Desteklenmeyen LinkedIn dosyası: ${file.name}`,
              description: "Yalnızca .zip veya .csv dosyaları yüklenebilir.",
            });
            continue;
          }

          setUploadingLinkedInFilename(file.name);
          try {
            const res = await uploadLinkedInArchive(file, category);
            if (res.status === "indexed") {
              indexedAny = true;
              pushToast({
                variant: "success",
                title: `LinkedIn arşivi indekslendi: ${res.filename}`,
                description: `"${res.category}" kategorisinde eklendi.`,
              });
            } else {
              pushToast({
                variant: "warning",
                title: `Mükerrer LinkedIn arşivi: ${res.filename}`,
                description: res.message,
              });
            }
          } catch (err) {
            hadError = true;
            const message =
              err instanceof ApiError
                ? err.message
                : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
            pushToast({
              variant: "error",
              title: `LinkedIn yükleme başarısız: ${file.name}`,
              description: message,
            });
          }
        }
      } finally {
        setIsUploadingLinkedIn(false);
        setUploadingLinkedInFilename(null);
        if (indexedAny) {
          await loadSources();
        }
      }

      return indexedAny && !hadError;
    },
    [loadSources, pushToast]
  );

  const handleSyncOutlook = useCallback(
    async (
      limit: number,
      category: string
    ): Promise<OutlookSyncResponse | null> => {
      setIsSyncingOutlook(true);
      try {
        const res = await syncOutlookEmails(limit, category);
        if (res.status === "synced") {
          pushToast({
            variant: "success",
            title: `${res.indexed_count} Outlook e-postası indekslendi`,
            description: res.message,
          });
          await loadSources();
        } else {
          pushToast({
            variant: "warning",
            title: "Yeni Outlook e-postası yok",
            description: res.message,
          });
        }
        return res;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
        pushToast({
          variant: "error",
          title: "Outlook senkronizasyonu başarısız",
          description: message,
        });
        if (err instanceof ApiError && err.status === 401) {
          void loadOutlookStatus();
        }
        return null;
      } finally {
        setIsSyncingOutlook(false);
      }
    },
    [loadOutlookStatus, loadSources, pushToast]
  );

  const handleSyncGmail = useCallback(
    async (payload: GmailSyncRequest): Promise<GmailSyncResponse | null> => {
      setIsSyncingGmail(true);
      try {
        const res = await syncGmailEmails(payload);
        if (res.status === "synced") {
          pushToast({
            variant: "success",
            title: `${res.indexed_count} Gmail e-postası indekslendi`,
            description: res.message,
          });
          await loadSources();
        } else {
          pushToast({
            variant: "warning",
            title: "Yeni Gmail e-postası yok",
            description: res.message,
          });
        }
        return res;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
        pushToast({
          variant: "error",
          title: "Gmail senkronizasyonu başarısız",
          description: message,
        });
        if (err instanceof ApiError && err.status === 401) {
          void loadGoogleStatus();
        }
        return null;
      } finally {
        setIsSyncingGmail(false);
      }
    },
    [loadGoogleStatus, loadSources, pushToast]
  );

  const handleSyncDrive = useCallback(
    async (
      payload: GoogleDriveSyncRequest
    ): Promise<GoogleDriveSyncResponse | null> => {
      setIsSyncingDrive(true);
      try {
        const res = await syncGoogleDriveFiles(payload);
        if (res.status === "synced") {
          pushToast({
            variant: "success",
            title: `${res.indexed_count} Google Drive belgesi indekslendi`,
            description: res.message,
          });
          await loadSources();
        } else {
          pushToast({
            variant: "warning",
            title: "Yeni Google Drive belgesi yok",
            description: res.message,
          });
        }
        return res;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
        pushToast({
          variant: "error",
          title: "Google Drive senkronizasyonu başarısız",
          description: message,
        });
        if (err instanceof ApiError && err.status === 401) {
          void loadGoogleStatus();
        }
        return null;
      } finally {
        setIsSyncingDrive(false);
      }
    },
    [loadGoogleStatus, loadSources, pushToast]
  );

  const handleDisconnectGoogle = useCallback(
    async (
      payload: GoogleDisconnectRequest
    ): Promise<GoogleDisconnectResponse | null> => {
      setIsDisconnectingGoogle(true);
      try {
        const res = await disconnectGoogle(payload);
        pushToast({
          variant: "info",
          title: "Google bağlantısı kesildi",
          description: res.message,
        });
        await Promise.all([loadGoogleStatus(), loadSources()]);
        return res;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Backend sunucusuna (${API_BASE_URL}) ulaşılamadı.`;
        pushToast({
          variant: "error",
          title: "Google bağlantısı kesilemedi",
          description: message,
        });
        return null;
      } finally {
        setIsDisconnectingGoogle(false);
      }
    },
    [loadGoogleStatus, loadSources, pushToast]
  );

  const handleUpdateSourceCategory = useCallback(
    async (contentHash: string, newCategory: string) => {
      setUpdatingCategoryHash(contentHash);
      try {
        const res = await updateSourceCategory(contentHash, newCategory);
        pushToast({
          variant: "success",
          title: "Kategori güncellendi",
          description: res.message,
        });
        await loadSources();
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Sunucuya ulaşılamadı (${API_BASE_URL}).`;
        pushToast({
          variant: "error",
          title: "Kategori güncellenemedi",
          description: message,
        });
      } finally {
        setUpdatingCategoryHash(null);
      }
    },
    [loadSources, pushToast]
  );

  const handleDeleteSource = useCallback(
    async (contentHash: string, filename: string) => {
      setDeletingSourceHash(contentHash);
      try {
        await deleteSource(contentHash);
        pushToast({
          variant: "info",
          title: "Belge kaldırıldı",
          description: `${filename} bilgi tabanından silindi.`,
        });
        await loadSources();
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Sunucuya ulaşılamadı (${API_BASE_URL}).`;
        pushToast({
          variant: "error",
          title: "Belge silinemedi",
          description: message,
        });
      } finally {
        setDeletingSourceHash(null);
      }
    },
    [loadSources, pushToast]
  );

  const handleSyncDesktop = useCallback(
    async (
      category: string,
      redactPii: boolean
    ): Promise<DesktopSyncResponse | null> => {
      setIsSyncingDesktop(true);
      try {
        const res = await syncDesktopFolder({
          category,
          redact_pii: redactPii,
        });
        if (res.status === "synced") {
          pushToast({
            variant: "success",
            title: `${res.indexed_count} masaüstü belgesi eklendi`,
            description: res.message,
          });
          await loadSources();
        } else {
          pushToast({
            variant: "info",
            title: "Masaüstü güncel",
            description: res.message,
          });
        }
        return res;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : `Sunucuya ulaşılamadı (${API_BASE_URL}).`;
        pushToast({
          variant: "error",
          title: "Masaüstü taranamadı",
          description: message,
        });
        return null;
      } finally {
        setIsSyncingDesktop(false);
      }
    },
    [loadSources, pushToast]
  );

  const handleAddTodoFromMessage = useCallback(
    async (text: string) => {
      try {
        const res = await createPlannerTask(text, "day");
        setPlannerRefreshKey((k) => k + 1);
        pushToast({
          variant: res.created ? "success" : "warning",
          title: res.created ? "Görevlere eklendi" : "Zaten görevlerde var",
          description: `${res.task.title} · ${res.message}`,
        });
      } catch (err) {
        pushToast({
          variant: "error",
          title: "Görev eklenemedi",
          description:
            err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
        });
      }
    },
    [pushToast]
  );

  const handleNewChat = useCallback(() => {
    setActiveSessionId(null);
  }, []);

  const handleSelectSession = useCallback((sessionId: string) => {
    setActiveSessionId(sessionId);
  }, []);

  const handleRenameSession = useCallback(
    (sessionId: string, newTitle: string) => {
      setSessions((prev) =>
        prev.map((s) => (s.id === sessionId ? { ...s, title: newTitle } : s))
      );
      void renameChatSessionApi(sessionId, newTitle).catch(() => {});
    },
    []
  );

  const handleDeleteSession = useCallback((sessionId: string) => {
    setSessions((prev) => prev.filter((s) => s.id !== sessionId));
    setActiveSessionId((prev) => (prev === sessionId ? null : prev));
    void deleteChatSessionApi(sessionId).catch(() => {});
  }, []);

  const handleClearChat = useCallback(() => {
    if (activeSessionId) {
      setSessions((prev) => prev.filter((s) => s.id !== activeSessionId));
      void deleteChatSessionApi(activeSessionId).catch(() => {});
    }
    setActiveSessionId(null);
  }, [activeSessionId]);

  const handleToggleTodoList = useCallback(() => {
    if (typeof window !== "undefined" && window.innerWidth >= 1280) {
      setDesktopPlannerVisible((prev) => !prev);
    } else {
      setPlannerOpen((prev) => !prev);
    }
  }, []);

  const handleSendMessage = useCallback(
    async (query: string) => {
      const nowIso = new Date().toISOString();
      const userMessage: ChatMessage = {
        id: makeId(),
        role: "user",
        content: query,
        createdAt: nowIso,
      };

      const historyPayload = messages
        .filter((m) => !m.isError && m.content.trim().length > 0)
        .slice(-6)
        .map((m) => ({ role: m.role, content: m.content }));

      let targetSessionId = activeSessionId;
      if (!targetSessionId) {
        targetSessionId = makeId();
        const newSession: ChatSession = {
          id: targetSessionId,
          title: generateChatTitle(query),
          category: selectedCategory,
          messages: [userMessage],
          updatedAt: nowIso,
        };
        setActiveSessionId(targetSessionId);
        setSessions((prev) => [newSession, ...prev]);
      } else {
        const sid = targetSessionId;
        setSessions((prev) => {
          const updated = prev.map((s) =>
            s.id === sid
              ? {
                  ...s,
                  messages: [...s.messages, userMessage],
                  updatedAt: nowIso,
                }
              : s
          );
          const current = updated.find((s) => s.id === sid);
          return current
            ? [current, ...updated.filter((s) => s.id !== sid)]
            : updated;
        });
      }

      const assistantMsgId = makeId();
      const createdAtIso = new Date().toISOString();
      let pendingMeta: {
        sources?: ChatMessage["sources"];
        retrievedChunks?: number;
        filtersApplied?: Record<string, string>;
      } = {};

      // Token'ları sessions state'ine dokunmadan yalnızca aktif streaming balonunda akıt
      let accumulated = "";
      let rafId: number | null = null;
      let finished = false;

      const cancelPendingFrame = () => {
        if (rafId !== null) {
          window.cancelAnimationFrame(rafId);
          rafId = null;
        }
      };

      const flushStreamingBubble = () => {
        rafId = null;
        if (finished) return;
        const text = accumulated;
        setStreamingState({
          sessionId: targetSessionId!,
          message: {
            id: assistantMsgId,
            role: "assistant",
            content: text,
            sources: pendingMeta.sources,
            retrievedChunks: pendingMeta.retrievedChunks,
            filtersApplied: pendingMeta.filtersApplied,
            createdAt: createdAtIso,
            isStreaming: true,
          },
        });
      };

      const commitFinalAssistant = (finalMsg: ChatMessage) => {
        finished = true;
        cancelPendingFrame();
        const sid = targetSessionId!;
        setStreamingState(null);
        setSessions((prev) =>
          prev.map((s) =>
            s.id === sid
              ? {
                  ...s,
                  messages: [...s.messages, finalMsg],
                  updatedAt: finalMsg.createdAt,
                }
              : s
          )
        );
      };

      setIsSending(true);

      try {
        await streamChatQuery(
          {
            query,
            source_type: selectedSourceType,
            category: selectedCategory,
            history: historyPayload,
          },
          {
            onMeta: (meta) => {
              pendingMeta = {
                sources: meta.sources,
                retrievedChunks: meta.retrieved_chunks,
                filtersApplied: meta.filters_applied,
              };
              if (meta.planner_updated) {
                setPlannerRefreshKey((k) => k + 1);
              }
            },
            onToken: (token) => {
              if (finished) return;
              accumulated += token;
              if (rafId === null) {
                rafId = window.requestAnimationFrame(flushStreamingBubble);
              }
            },
          }
        );

        if (accumulated.length > 0) {
          commitFinalAssistant({
            id: assistantMsgId,
            role: "assistant",
            content: accumulated,
            sources: pendingMeta.sources,
            retrievedChunks: pendingMeta.retrievedChunks,
            filtersApplied: pendingMeta.filtersApplied,
            createdAt: createdAtIso,
            isStreaming: false,
          });
        } else {
          finished = true;
          cancelPendingFrame();
          setStreamingState(null);
        }
      } catch (err) {
        const detail =
          err instanceof ApiError
            ? err.message
            : `Sunucuya bağlanılamadı (${API_BASE_URL}).`;
        commitFinalAssistant({
          id: assistantMsgId,
          role: "assistant",
          content: accumulated ? `${accumulated}\n\n${detail}` : detail,
          isError: true,
          isStreaming: false,
          createdAt: createdAtIso,
        });
        pushToast({
          variant: "error",
          title: "Yanıt alınamadı",
          description: detail,
        });
      } finally {
        finished = true;
        cancelPendingFrame();
        setStreamingState(null);
        setIsSending(false);
      }
    },
    [activeSessionId, messages, pushToast, selectedCategory, selectedSourceType]
  );

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#09090B] text-zinc-100">
      <TopStatusBar
        onToggleMobileSidebar={() => setMobileSidebarOpen(true)}
        onTogglePlanner={() => setPlannerOpen(true)}
      />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <Sidebar
          sessions={sessions}
          activeSessionId={activeSessionId}
          selectedCategory={selectedCategory}
          totalDocuments={sourcesData?.total_sources ?? 0}
          plannerVisible={desktopPlannerVisible}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
          onNewChat={handleNewChat}
          onSelectSession={handleSelectSession}
          onRenameSession={handleRenameSession}
          onDeleteSession={handleDeleteSession}
          onSelectCategory={setSelectedCategory}
          onOpenDocuments={() => setDocumentsModalOpen(true)}
          onToggleTodoList={handleToggleTodoList}
        />

        <ChatWorkspace
          messages={messages}
          streamingMessage={
            streamingState && streamingState.sessionId === activeSessionId
              ? streamingState.message
              : null
          }
          isSending={isSending}
          isUploading={isUploading}
          uploadingFilename={uploadingFilename}
          selectedCategory={selectedCategory}
          selectedSourceType={selectedSourceType}
          availableCategories={sourcesData?.categories ?? []}
          availableSourceTypes={sourcesData?.source_types ?? []}
          totalSources={sourcesData?.total_sources ?? 0}
          onSelectCategory={setSelectedCategory}
          onSelectSourceType={setSelectedSourceType}
          onSendMessage={handleSendMessage}
          onUploadFiles={handleUploadFiles}
          onAddTodoFromMessage={handleAddTodoFromMessage}
          onClearChat={handleClearChat}
        />

        {/* Sağ panel: hava durumu + yapılacaklar (geniş ekranlarda açılıp kapanabilir) */}
        {desktopPlannerVisible && (
          <aside className="hidden h-full w-80 shrink-0 border-l border-white/10 bg-[#0B0B0E]/90 backdrop-blur-xl xl:block">
            <PlannerPanel refreshKey={plannerRefreshKey} onNotify={pushToast} />
          </aside>
        )}
      </div>

      {/* Dar ekranlarda planlayıcı çekmecesi */}
      <AnimatePresence>
        {plannerOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setPlannerOpen(false)}
              className="fixed inset-0 z-40 bg-black/70 backdrop-blur-sm xl:hidden"
            />
            <motion.aside
              initial={{ x: 340 }}
              animate={{ x: 0 }}
              exit={{ x: 340 }}
              transition={{ type: "spring", stiffness: 360, damping: 34 }}
              className="fixed inset-y-0 right-0 z-50 flex w-[22rem] max-w-[92vw] flex-col border-l border-white/10 bg-[#0B0B0E] shadow-2xl xl:hidden"
            >
              <div className="flex h-14 shrink-0 items-center justify-between border-b border-white/10 px-4">
                <span className="text-xs font-semibold text-zinc-200">Planım</span>
                <button
                  type="button"
                  onClick={() => setPlannerOpen(false)}
                  aria-label="Kapat"
                  className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="min-h-0 flex-1">
                <PlannerPanel refreshKey={plannerRefreshKey} onNotify={pushToast} />
              </div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <DocumentsModal
        open={documentsModalOpen}
        sourcesData={sourcesData}
        sourcesLoading={sourcesLoading}
        desktopStatus={desktopStatus}
        outlookStatus={outlookStatus}
        googleStatus={googleStatus}
        selectedCategory={selectedCategory}
        updatingCategoryHash={updatingCategoryHash}
        deletingSourceHash={deletingSourceHash}
        onClose={() => setDocumentsModalOpen(false)}
        onSelectCategory={setSelectedCategory}
        onUpdateSourceCategory={handleUpdateSourceCategory}
        onDeleteSource={handleDeleteSource}
        onRefreshSources={() => void loadSources()}
        onOpenDesktopModal={() => setDesktopModalOpen(true)}
        onOpenLinkedInModal={() => setLinkedInModalOpen(true)}
        onOpenOutlookModal={() => setOutlookModalOpen(true)}
        onOpenGoogleModal={(tab) => {
          setGoogleModalTab(tab);
          setGoogleModalOpen(true);
        }}
      />

      <DesktopSyncModal
        open={desktopModalOpen}
        desktopStatus={desktopStatus}
        isSyncing={isSyncingDesktop}
        onClose={() => setDesktopModalOpen(false)}
        onStatusChange={setDesktopStatus}
        onSyncDesktop={handleSyncDesktop}
        onNotify={pushToast}
      />

      <LinkedInImportModal
        open={linkedInModalOpen}
        isUploading={isUploadingLinkedIn}
        uploadingFilename={uploadingLinkedInFilename}
        onClose={() => setLinkedInModalOpen(false)}
        onUploadFiles={handleUploadLinkedIn}
      />

      <OutlookConnectModal
        open={outlookModalOpen}
        outlookStatus={outlookStatus}
        isSyncing={isSyncingOutlook}
        onClose={() => setOutlookModalOpen(false)}
        onStatusChange={setOutlookStatus}
        onSyncEmails={handleSyncOutlook}
        onNotify={pushToast}
      />

      <GoogleConnectModal
        open={googleModalOpen}
        initialTab={googleModalTab}
        googleStatus={googleStatus}
        isSyncingGmail={isSyncingGmail}
        isSyncingDrive={isSyncingDrive}
        isDisconnecting={isDisconnectingGoogle}
        onClose={() => setGoogleModalOpen(false)}
        onStatusChange={setGoogleStatus}
        onSyncGmail={handleSyncGmail}
        onSyncDrive={handleSyncDrive}
        onDisconnect={handleDisconnectGoogle}
        onNotify={pushToast}
      />

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}

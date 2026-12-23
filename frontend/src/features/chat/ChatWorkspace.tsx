"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowUp,
  Check,
  Copy,
  Filter,
  ListPlus,
  Loader2,
  Paperclip,
  RotateCcw,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Upload,
} from "lucide-react";
import { hideCitationMarkers } from "@/lib/answerText";
import {
  ALLOWED_EXTENSIONS,
  DEFAULT_CATEGORIES,
  type ChatMessage,
  type FeedbackRating,
} from "@/lib/types";
import { SourceBadges } from "./SourceBadges";

interface ChatWorkspaceProps {
  messages: ChatMessage[];
  streamingMessage: ChatMessage | null;
  isSending: boolean;
  isUploading: boolean;
  uploadingFilename: string | null;
  selectedCategory: string | null;
  selectedSourceType: string | null;
  availableCategories: string[];
  availableSourceTypes: string[];
  totalSources: number;
  onSelectCategory: (category: string | null) => void;
  onSelectSourceType: (sourceType: string | null) => void;
  onSendMessage: (query: string) => Promise<void>;
  onFeedback: (messageId: string, rating: FeedbackRating) => Promise<void>;
  onUploadFiles: (files: File[], category: string) => Promise<void>;
  onAddTodoFromMessage: (text: string) => Promise<void>;
  onClearChat: () => void;
}

const EXAMPLE_PROMPTS = [
  {
    title: "Bugün ne yapacağım?",
    prompt: "Bugün ne yapacağım?",
    tag: "Planım",
  },
  {
    title: "Bu haftanın planı",
    prompt: "Bu hafta neler var?",
    tag: "Planım",
  },
  {
    title: "Hava nasıl?",
    prompt: "Bugün hava nasıl?",
    tag: "Hava",
  },
  {
    title: "E-postalarımı özetle",
    prompt: "Son e-postalarımda önemli bir şey var mı?",
    tag: "E-posta",
  },
];

const THINKING_STEPS = [
  "Düşünüyorum...",
  "Notlarına bakıyorum...",
  "Yanıtı hazırlıyorum...",
];

const SOURCE_TYPE_LABELS: Record<string, string> = {
  desktop: "Masaüstü",
  local_file: "Yerel Dosyalar",
  gmail: "Gmail",
  outlook: "Outlook",
  google_drive: "Google Drive",
  linkedin: "LinkedIn",
};

export function ChatWorkspace({
  messages,
  streamingMessage,
  isSending,
  isUploading,
  uploadingFilename,
  selectedCategory,
  selectedSourceType,
  availableCategories,
  availableSourceTypes,
  onSelectCategory,
  onSelectSourceType,
  onSendMessage,
  onFeedback,
  onUploadFiles,
  onAddTodoFromMessage,
  onClearChat,
}: ChatWorkspaceProps) {
  const [input, setInput] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [todoDraftMsgId, setTodoDraftMsgId] = useState<string | null>(null);
  const [todoDraftText, setTodoDraftText] = useState("");
  const [savingTodo, setSavingTodo] = useState(false);
  const [thinkingIdx, setThinkingIdx] = useState(0);
  const scrollAnchorRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragCounterRef = useRef(0);

  const mergedCategories = useMemo(() => {
    const set = new Set<string>(DEFAULT_CATEGORIES);
    for (const c of availableCategories) {
      if (c) set.add(c);
    }
    return Array.from(set);
  }, [availableCategories]);

  const mergedSourceTypes = useMemo(() => {
    const set = new Set<string>([
      "desktop",
      "local_file",
      "linkedin",
      "outlook",
      "gmail",
      "google_drive",
    ]);
    for (const s of availableSourceTypes) {
      if (s) set.add(s);
    }
    return Array.from(set);
  }, [availableSourceTypes]);

  const isActivelyStreaming = Boolean(streamingMessage);

  useEffect(() => {
    scrollAnchorRef.current?.scrollIntoView({
      behavior: isActivelyStreaming ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, streamingMessage?.content, isSending, isActivelyStreaming]);

  useEffect(() => {
    if (!isSending) {
      setThinkingIdx(0);
      return;
    }
    const timer = setInterval(() => {
      setThinkingIdx((prev) => (prev + 1) % THINKING_STEPS.length);
    }, 2200);
    return () => clearInterval(timer);
  }, [isSending]);

  const adjustTextareaHeight = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  const handleSubmit = async () => {
    const trimmed = input.trim();
    if (!trimmed || isSending) return;
    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    await onSendMessage(trimmed);
  };

  const handleCopy = async (id: string, content: string) => {
    try {
      await navigator.clipboard.writeText(hideCitationMarkers(content));
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1600);
    } catch {
      // Clipboard API engellenirse sessizce geç
    }
  };

  const handleFilesSelected = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || isUploading) return;
    const files = Array.from(fileList);
    void onUploadFiles(files, selectedCategory ?? "genel");
  };

  const hasActiveFilter = Boolean(selectedCategory || selectedSourceType);
  const filtersVisible = showFilters || hasActiveFilter;

  return (
    <main
      onDragEnter={(e) => {
        e.preventDefault();
        if (e.dataTransfer.types.includes("Files")) {
          dragCounterRef.current += 1;
          setIsDragOver(true);
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
      }}
      onDragLeave={(e) => {
        e.preventDefault();
        dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
        if (dragCounterRef.current === 0) {
          setIsDragOver(false);
        }
      }}
      onDrop={(e) => {
        e.preventDefault();
        dragCounterRef.current = 0;
        setIsDragOver(false);
        handleFilesSelected(e.dataTransfer.files);
      }}
      className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[#09090B]"
    >
      {/* Sürükle-Bırak Belge Yükleme Katmanı */}
      <AnimatePresence>
        {isDragOver && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="pointer-events-none absolute inset-3 z-40 flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-white/30 bg-[#09090B]/90 backdrop-blur-md"
          >
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-white/15 bg-white/[0.08] text-zinc-100">
              <Upload className="h-5 w-5" />
            </div>
            <p className="text-sm font-semibold text-zinc-100">
              Belgeleri sohbete bırakın
            </p>
            <p className="mt-1 text-xs text-zinc-400">
              PDF, Word, Excel, PowerPoint, TXT, MD veya CSV dosyaları{" "}
              <span className="capitalize text-zinc-200">
                {selectedCategory ?? "genel"}
              </span>{" "}
              kategorisine eklenir
            </p>
          </motion.div>
        )}
      </AnimatePresence>
      {/* Çok hafif üst ortam ışığı (minimalist derinlik) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-72 bg-[radial-gradient(ellipse_60%_50%_at_50%_-10%,rgba(255,255,255,0.055),transparent_70%)]"
      />

      {/* Üst Filtre Çubuğu */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] bg-[#09090B]/70 px-4 py-2.5 backdrop-blur-xl lg:px-6">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowFilters((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium text-zinc-500 transition-colors hover:bg-white/[0.05] hover:text-zinc-200"
          >
            <Filter className="h-3 w-3" />
            Filtrele
          </button>

          {/* Kategori Hapları */}
          <div className={`${filtersVisible ? "flex" : "hidden"} flex-wrap items-center gap-1 rounded-xl border border-white/[0.08] bg-white/[0.02] p-0.5`}>
            <FilterPill
              layoutGroup="chat-cat-filter"
              label="Tümü"
              active={selectedCategory === null}
              onClick={() => onSelectCategory(null)}
            />
            {mergedCategories.map((cat) => (
              <FilterPill
                key={cat}
                layoutGroup="chat-cat-filter"
                label={cat}
                capitalize
                active={selectedCategory === cat}
                onClick={() =>
                  onSelectCategory(selectedCategory === cat ? null : cat)
                }
              />
            ))}
          </div>

          {/* Kaynak Türü Hapları */}
          <div className={`${filtersVisible ? "flex" : "hidden"} flex-wrap items-center gap-1 rounded-xl border border-white/[0.08] bg-white/[0.02] p-0.5`}>
            <FilterPill
              layoutGroup="chat-src-filter"
              label="Tüm Kaynaklar"
              active={selectedSourceType === null}
              onClick={() => onSelectSourceType(null)}
            />
            {mergedSourceTypes.map((st) => (
              <FilterPill
                key={st}
                layoutGroup="chat-src-filter"
                label={SOURCE_TYPE_LABELS[st] ?? st}
                active={selectedSourceType === st}
                onClick={() =>
                  onSelectSourceType(selectedSourceType === st ? null : st)
                }
              />
            ))}
          </div>

          {hasActiveFilter && (
            <button
              type="button"
              onClick={() => {
                onSelectCategory(null);
                onSelectSourceType(null);
              }}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-zinc-400 transition-colors hover:bg-white/[0.05] hover:text-zinc-100"
            >
              <RotateCcw className="h-3 w-3" />
              Sıfırla
            </button>
          )}
        </div>

        {messages.length > 0 && (
          <button
            type="button"
            onClick={onClearChat}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.02] px-2.5 py-1 text-[11px] text-zinc-400 transition-colors hover:border-white/20 hover:text-zinc-100"
          >
            <Trash2 className="h-3 w-3" />
            Sohbeti Temizle
          </button>
        )}
      </div>

      {/* Sohbet Akışı */}
      <div className="relative z-10 flex-1 overflow-y-auto px-4 py-6 lg:px-8">
        <div className="mx-auto flex w-full max-w-3xl flex-col">
          {messages.length === 0 ? (
            <motion.div
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
              className="my-auto flex flex-col items-center py-10 text-center sm:py-16"
            >
              <div className="mb-5 flex h-12 w-12 items-center justify-center rounded-2xl border border-white/15 bg-gradient-to-b from-white/[0.1] to-white/[0.02] shadow-lg shadow-black/40">
                <Sparkles className="h-5 w-5 text-zinc-100" />
              </div>

              <h1 className="text-2xl font-semibold tracking-tight text-zinc-100 sm:text-3xl">
                Bugün sana nasıl yardımcı olabilirim?
              </h1>
              <p className="mt-2.5 max-w-md text-sm leading-relaxed text-zinc-400">
                Yapılacaklarını yaz, planını sor; belgelerin ve e-postaların
                hakkında soru sor.
              </p>

              <div className="mt-4 max-w-md rounded-2xl border border-white/10 bg-white/[0.025] px-4 py-3 text-left text-xs leading-relaxed text-zinc-400">
                <span className="font-medium text-zinc-200">İpucu:</span>{" "}
                “Yarın saat 15:00’te doktora gitmem lazım” yazarsan listene eklerim.
                “Bugün ne yapacağım?” dediğinde de günün planını gösteririm.
              </div>

              {/* Örnek Soru Kartları */}
              <div className="mt-8 grid w-full grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
                {EXAMPLE_PROMPTS.map((item, index) => (
                  <motion.button
                    key={item.title}
                    type="button"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{
                      duration: 0.28,
                      delay: 0.08 + index * 0.05,
                      ease: [0.16, 1, 0.3, 1],
                    }}
                    whileHover={{ y: -2 }}
                    onClick={() => void onSendMessage(item.prompt)}
                    className="group rounded-2xl border border-white/10 bg-white/[0.02] p-4 backdrop-blur-md transition-colors hover:border-white/20 hover:bg-white/[0.045]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-zinc-200 group-hover:text-white">
                        {item.title}
                      </span>
                      <span className="rounded-md border border-white/[0.08] bg-white/[0.03] px-1.5 py-0.5 text-[10px] text-zinc-500">
                        {item.tag}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-zinc-500 transition-colors group-hover:text-zinc-400">
                      {item.prompt}
                    </p>
                  </motion.button>
                ))}
              </div>
            </motion.div>
          ) : (
            <div className="space-y-6 pb-4">
              <AnimatePresence initial={false}>
                {messages.map((msg) => {
                  const isUser = msg.role === "user";
                  return (
                    <motion.div
                      key={msg.id}
                      initial={{ opacity: 0, y: 12 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
                      className={`flex ${isUser ? "justify-end" : "justify-start"}`}
                    >
                      {isUser ? (
                        <div className="max-w-[82%] rounded-2xl rounded-tr-sm border border-white/15 bg-zinc-800/75 px-3.5 py-2 text-[13.5px] leading-snug text-zinc-100 shadow-lg shadow-black/25 backdrop-blur-md">
                          <p className="whitespace-pre-wrap">{msg.content}</p>
                        </div>
                      ) : (
                        <div
                          className={`w-full rounded-2xl border px-5 py-4 backdrop-blur-md ${
                            msg.isError
                              ? "border-rose-500/25 bg-rose-500/[0.05]"
                              : "border-white/10 bg-white/[0.025]"
                          }`}
                        >
                          <div className="mb-2.5 flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="flex h-5 w-5 items-center justify-center rounded-md border border-white/15 bg-white/[0.06] font-mono text-[10px] font-semibold text-zinc-200">
                                Q
                              </span>
                              <span className="text-xs font-medium text-zinc-300">
                                Kişisel Asistan
                              </span>
                            </div>

                            <div className="flex items-center gap-1">
                              {!msg.isStreaming && !msg.isError && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (todoDraftMsgId === msg.id) {
                                      setTodoDraftMsgId(null);
                                      return;
                                    }
                                    const firstLine = msg.content
                                      .split("\n")
                                      .map((l) =>
                                        l
                                          .replace(/^[-*•\d.)\s#]+/, "")
                                          .replace(/\*\*/g, "")
                                          .trim()
                                      )
                                      .find((l) => l.length > 4);
                                    setTodoDraftText(
                                      (firstLine ?? msg.content)
                                        .slice(0, 140)
                                        .trim()
                                    );
                                    setTodoDraftMsgId(msg.id);
                                  }}
                                  aria-label="Görevlere ekle"
                                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-emerald-300"
                                >
                                  <ListPlus className="h-3 w-3" />
                                  <span className="hidden sm:inline">
                                    Görev ekle
                                  </span>
                                </button>
                              )}

                              <button
                                type="button"
                                onClick={() =>
                                  void handleCopy(msg.id, msg.content)
                                }
                                aria-label="Yanıtı kopyala"
                                className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
                              >
                                {copiedId === msg.id ? (
                                  <>
                                    <Check className="h-3 w-3 text-emerald-400" />
                                    <span className="text-emerald-400">
                                      Kopyalandı
                                    </span>
                                  </>
                                ) : (
                                  <>
                                    <Copy className="h-3 w-3" />
                                    <span className="hidden sm:inline">
                                      Kopyala
                                    </span>
                                  </>
                                )}
                              </button>
                            </div>
                          </div>

                          {todoDraftMsgId === msg.id && (
                            <form
                              onSubmit={(e) => {
                                e.preventDefault();
                                const text = todoDraftText.trim();
                                if (!text || savingTodo) return;
                                setSavingTodo(true);
                                void onAddTodoFromMessage(text).finally(() => {
                                  setSavingTodo(false);
                                  setTodoDraftMsgId(null);
                                  setTodoDraftText("");
                                });
                              }}
                              className="mb-3 flex items-center gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/[0.06] px-2.5 py-1.5"
                            >
                              <input
                                autoFocus
                                value={todoDraftText}
                                disabled={savingTodo}
                                onChange={(e) =>
                                  setTodoDraftText(e.target.value)
                                }
                                placeholder="Görevi düzenle (örn. yarın raporu teslim et)…"
                                className="min-w-0 flex-1 bg-transparent text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
                              />
                              <button
                                type="submit"
                                disabled={!todoDraftText.trim() || savingTodo}
                                className="shrink-0 rounded-lg bg-emerald-400 px-2.5 py-1 text-[11px] font-semibold text-zinc-950 hover:bg-emerald-300 disabled:opacity-50"
                              >
                                {savingTodo ? "Ekleniyor…" : "Ekle"}
                              </button>
                            </form>
                          )}

                          <div className="rag-markdown text-[14px] text-zinc-200">
                            <ReactMarkdown remarkPlugins={[remarkGfm]}>
                              {hideCitationMarkers(msg.content)}
                            </ReactMarkdown>
                            {msg.isStreaming && (
                              <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-zinc-400 align-middle" />
                            )}
                          </div>

                          {!msg.isStreaming && msg.sources && msg.sources.length > 0 && (
                            <SourceBadges sources={msg.sources} />
                          )}

                          {!msg.isStreaming && !msg.isError && (
                            <div className="mt-3 flex items-center gap-1 text-[11px] text-zinc-500">
                              <span className="mr-1">
                                {msg.feedback
                                  ? "Geri bildirimin kaydedildi"
                                  : "Bu cevap doğru mu?"}
                              </span>
                              {(["up", "down"] as const).map((rating) => {
                                const Icon =
                                  rating === "up" ? ThumbsUp : ThumbsDown;
                                const active = msg.feedback === rating;
                                return (
                                  <button
                                    key={rating}
                                    type="button"
                                    aria-pressed={active}
                                    aria-label={
                                      rating === "up"
                                        ? "Cevabı beğen"
                                        : "Cevabı beğenme"
                                    }
                                    onClick={() =>
                                      void onFeedback(msg.id, rating)
                                    }
                                    className={`rounded-md p-1 transition-colors hover:bg-white/[0.06] ${
                                      active
                                        ? rating === "up"
                                          ? "text-emerald-400"
                                          : "text-rose-400"
                                        : "hover:text-zinc-200"
                                    }`}
                                  >
                                    <Icon className="h-3.5 w-3.5" />
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      )}
                    </motion.div>
                  );
                })}
              </AnimatePresence>

              {/* Canlı Akışlı Asistan Mesajı (son haliyle aynı biçimde akar) */}
              {streamingMessage && (
                <div className="flex justify-start">
                  <div className="w-full rounded-2xl border border-white/10 bg-white/[0.025] px-5 py-4 backdrop-blur-md">
                    <div className="mb-2.5 flex items-center gap-2">
                      <span className="flex h-5 w-5 items-center justify-center rounded-md border border-white/15 bg-white/[0.06] font-mono text-[10px] font-semibold text-zinc-200">
                        Q
                      </span>
                      <span className="text-xs font-medium text-zinc-300">
                        Kişisel Asistan
                      </span>
                    </div>
                    <div className="rag-markdown rag-writing text-[14px] text-zinc-200">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>
                        {streamingMessage.content}
                      </ReactMarkdown>
                    </div>
                  </div>
                </div>
              )}

              {/* Düşünüyor animasyonu (ilk kelime gelene kadar gösterilir) */}
              <AnimatePresence>
                {isSending && !streamingMessage && (
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -6 }}
                    transition={{ duration: 0.22 }}
                    className="flex justify-start"
                  >
                    <div className="flex items-center gap-3 rounded-2xl border border-white/10 bg-white/[0.025] px-4 py-3.5 backdrop-blur-md">
                      <div className="flex items-center gap-1">
                        {[0, 1, 2].map((dot) => (
                          <motion.span
                            key={dot}
                            animate={{
                              opacity: [0.25, 1, 0.25],
                              scale: [0.85, 1.1, 0.85],
                            }}
                            transition={{
                              duration: 1.2,
                              repeat: Infinity,
                              delay: dot * 0.18,
                              ease: "easeInOut",
                            }}
                            className="h-1.5 w-1.5 rounded-full bg-zinc-300"
                          />
                        ))}
                      </div>
                      <AnimatePresence mode="wait">
                        <motion.span
                          key={thinkingIdx}
                          initial={{ opacity: 0, y: 4 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, y: -4 }}
                          transition={{ duration: 0.2 }}
                          className="text-xs font-medium text-zinc-400"
                        >
                          {THINKING_STEPS[thinkingIdx]}
                        </motion.span>
                      </AnimatePresence>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          )}
          <div ref={scrollAnchorRef} />
        </div>
      </div>

      {/* Alt Sohbet Giriş Alanı (Composer) */}
      <div className="relative z-10 border-t border-white/[0.08] bg-[#09090B]/85 px-4 py-2.5 backdrop-blur-xl lg:px-8">
        <div className="mx-auto w-full max-w-3xl">
          {(selectedCategory || selectedSourceType || isUploading) && (
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5 px-1">
              {isUploading && (
                <span className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-300">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  <span>
                    {uploadingFilename
                      ? `${uploadingFilename} ekleniyor…`
                      : "Belge ekleniyor…"}
                  </span>
                </span>
              )}
              {selectedCategory && (
                <span className="rounded-md border border-white/10 bg-white/[0.05] px-1.5 py-0.5 text-[10px] capitalize text-zinc-300">
                  kategori: {selectedCategory}
                </span>
              )}
              {selectedSourceType && (
                <span className="rounded-md border border-white/10 bg-white/[0.05] px-1.5 py-0.5 text-[10px] text-zinc-300">
                  kaynak:{" "}
                  {SOURCE_TYPE_LABELS[selectedSourceType] ?? selectedSourceType}
                </span>
              )}
            </div>
          )}

          <div className="flex items-end gap-2 rounded-2xl border border-white/10 bg-zinc-900/70 px-2.5 py-1.5 shadow-xl shadow-black/40 backdrop-blur-xl transition-colors focus-within:border-white/25">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={ALLOWED_EXTENSIONS.join(",")}
              onChange={(e) => {
                handleFilesSelected(e.target.files);
                e.target.value = "";
              }}
              className="hidden"
            />
            <button
              type="button"
              disabled={isUploading}
              onClick={() => fileInputRef.current?.click()}
              title="Belge ekle (PDF, Word, Excel, PowerPoint, TXT, MD, CSV)"
              aria-label="Belge ekle"
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl text-zinc-400 transition-colors hover:bg-white/[0.07] hover:text-zinc-100 disabled:opacity-40"
            >
              {isUploading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-400" />
              ) : (
                <Paperclip className="h-3.5 w-3.5" />
              )}
            </button>

            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              disabled={isSending}
              onChange={(e) => {
                setInput(e.target.value);
                adjustTextareaHeight();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSubmit();
                }
              }}
              placeholder="Bir şey sor ya da yapılacak ekle… (örn. yarın doktora gitmem lazım)"
              className="max-h-36 min-h-[28px] w-full resize-none bg-transparent py-1 text-sm leading-snug text-zinc-100 placeholder:text-zinc-500 focus:outline-none disabled:opacity-60"
            />

            <button
              type="button"
              disabled={!input.trim() || isSending}
              onClick={() => void handleSubmit()}
              aria-label="Soruyu gönder"
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-zinc-100 text-zinc-950 transition-all hover:bg-white active:scale-95 disabled:cursor-not-allowed disabled:bg-zinc-800 disabled:text-zinc-600"
            >
              <ArrowUp className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </main>
  );
}

function FilterPill({
  layoutGroup,
  label,
  active,
  capitalize = false,
  onClick,
}: {
  layoutGroup: string;
  label: string;
  active: boolean;
  capitalize?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`relative rounded-lg px-2.5 py-1 text-[11px] font-medium transition-colors ${
        capitalize ? "capitalize" : ""
      } ${active ? "text-zinc-950" : "text-zinc-400 hover:text-zinc-200"}`}
    >
      {active && (
        <motion.span
          layoutId={layoutGroup}
          transition={{ type: "spring", stiffness: 450, damping: 34 }}
          className="absolute inset-0 rounded-lg bg-zinc-100"
        />
      )}
      <span className="relative z-10">{label}</span>
    </button>
  );
}

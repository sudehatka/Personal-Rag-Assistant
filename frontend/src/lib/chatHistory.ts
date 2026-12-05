import type { ChatMessage } from "./types";

export interface ChatSession {
  id: string;
  title: string;
  category: string | null;
  messages: ChatMessage[];
  updatedAt: string;
}

const STORAGE_KEY = "personal_rag_chats_v1";
const MAX_SESSIONS = 40;

function trCapitalize(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return trimmed;
  const first =
    trimmed[0] === "i"
      ? "İ"
      : trimmed[0] === "ı"
        ? "I"
        : trimmed[0].toUpperCase();
  return first + trimmed.slice(1);
}

/**
 * Sohbetin ilk kullanıcı mesajından kısa, anlamlı ve Türkçe bir başlık üretir.
 */
export function generateChatTitle(rawMessage: string): string {
  const normalized = rawMessage
    .replace(/\s+/g, " ")
    .trim();

  if (!normalized) return "Yeni Sohbet";

  const lower = normalized
    .replace(/İ/g, "i")
    .replace(/I/g, "ı")
    .toLowerCase();

  // Sık kullanılan planlayıcı ve hava durumu ifadeleri için net başlıklar
  if (/(?:bugün|bu gün).*(?:ne yap|yapılacak|plan|program|görev)/.test(lower)) {
    return "Bugünün Planı";
  }
  if (/yarın.*(?:ne yap|yapılacak|plan|program|görev)/.test(lower)) {
    return "Yarının Planı";
  }
  if (/(?:bu hafta|haftalık).*(?:ne|plan|yapılacak|görev)/.test(lower)) {
    return "Haftalık Plan";
  }
  if (/(?:bu ay|aylık).*(?:ne|plan|yapılacak|görev)/.test(lower)) {
    return "Aylık Plan";
  }
  if (/hava\s+(?:durumu|nasıl|kaç derece)|yağmur yağacak mı/.test(lower)) {
    return "Hava Durumu";
  }
  if (/(?:e-?posta|mail).*(?:özet|önemli|var mı)/.test(lower)) {
    return "E-posta Özeti";
  }

  // Baştaki konuşma dolgu kelimelerini sadeleştir
  let cleaned = normalized
    .replace(
      /^(?:merhaba|selam|hey|lütfen|acaba|bana|bir|şu|bu|yapılacaklar\s+listeme\s+ekle|yapılacaklara\s+ekle|listeme\s+ekle|not\s+al|not\s+et)\s*[:,.-]?\s*/i,
      ""
    )
    .replace(/[?!.]+$/g, "")
    .trim();

  if (!cleaned) cleaned = normalized.replace(/[?!.]+$/g, "").trim();

  // En fazla 6 kelime ve 42 karakter olacak şekilde temiz kes
  const words = cleaned.split(" ").filter(Boolean);
  let title = words.slice(0, 6).join(" ");
  if (title.length > 42) {
    title = `${title.slice(0, 39).trimEnd()}…`;
  } else if (words.length > 6) {
    title = `${title}…`;
  }

  return trCapitalize(title) || "Yeni Sohbet";
}

export function loadChatSessions(): ChatSession[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is ChatSession =>
          Boolean(item) &&
          typeof item.id === "string" &&
          typeof item.title === "string" &&
          Array.isArray(item.messages)
      )
      .slice(0, MAX_SESSIONS);
  } catch {
    return [];
  }
}

export function saveChatSessions(sessions: ChatSession[]): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify(sessions.slice(0, MAX_SESSIONS))
    );
  } catch {
    // Depolama kotası doluysa sessizce devam et
  }
}

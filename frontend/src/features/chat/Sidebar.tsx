"use client";

import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Check,
  CheckSquare,
  FileText,
  GraduationCap,
  MessageSquare,
  Pencil,
  SquarePen,
  Trash2,
  User,
  X,
} from "lucide-react";
import type { ChatSession } from "@/lib/chatHistory";

interface SidebarProps {
  sessions: ChatSession[];
  activeSessionId: string | null;
  selectedCategory: string | null;
  totalDocuments: number;
  plannerVisible: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onNewChat: () => void;
  onSelectSession: (sessionId: string) => void;
  onRenameSession: (sessionId: string, newTitle: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onSelectCategory: (category: string | null) => void;
  onOpenDocuments: () => void;
  onToggleTodoList: () => void;
}

export function Sidebar(props: SidebarProps) {
  const { mobileOpen, onCloseMobile } = props;

  return (
    <>
      {/* Masaüstü Sabit Kenar Çubuğu */}
      <aside className="hidden h-full w-72 shrink-0 flex-col border-r border-white/10 bg-[#0B0B0E]/95 backdrop-blur-xl lg:flex">
        <SidebarContent {...props} />
      </aside>

      {/* Mobil Çekmece (Drawer) */}
      <AnimatePresence>
        {mobileOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={onCloseMobile}
              className="fixed inset-0 z-40 bg-black/70 backdrop-blur-sm lg:hidden"
            />
            <motion.aside
              initial={{ x: -300 }}
              animate={{ x: 0 }}
              exit={{ x: -300 }}
              transition={{ type: "spring", stiffness: 360, damping: 34 }}
              className="fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-white/10 bg-[#0B0B0E] shadow-2xl lg:hidden"
            >
              <div className="flex h-14 items-center justify-between border-b border-white/10 px-4">
                <span className="text-xs font-semibold tracking-tight text-zinc-200">
                  Menü
                </span>
                <button
                  type="button"
                  onClick={onCloseMobile}
                  aria-label="Menüyü kapat"
                  className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <SidebarContent {...props} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}

function SidebarContent({
  sessions,
  activeSessionId,
  selectedCategory,
  totalDocuments,
  plannerVisible,
  onCloseMobile,
  onNewChat,
  onSelectSession,
  onRenameSession,
  onDeleteSession,
  onSelectCategory,
  onOpenDocuments,
  onToggleTodoList,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");

  const personalActive = selectedCategory === "kişisel";
  const schoolActive = selectedCategory === "okul";

  const commitRename = () => {
    if (editingId && editingTitle.trim()) {
      onRenameSession(editingId, editingTitle.trim());
    }
    setEditingId(null);
    setEditingTitle("");
  };

  return (
    <div className="flex flex-1 flex-col overflow-hidden px-3 py-4">
      {/* Yeni Sohbet Butonu (Gemini stili) */}
      <button
        type="button"
        onClick={() => {
          onNewChat();
          onCloseMobile();
        }}
        className="group flex w-full items-center gap-2.5 rounded-full border border-white/10 bg-white/[0.04] px-4 py-2.5 text-xs font-medium text-zinc-100 transition-all hover:border-white/20 hover:bg-white/[0.08] active:scale-[0.99]"
      >
        <SquarePen className="h-4 w-4 text-zinc-300 transition-colors group-hover:text-white" />
        <span>Yeni sohbet</span>
      </button>

      {/* Kategoriler: Kişisel, Okul, Yüklü Belgeler, To-Do List */}
      <nav aria-label="Kategoriler" className="mt-5 space-y-1">
        <p className="px-3 pb-1 text-[11px] font-medium text-zinc-500">
          Kategoriler
        </p>

        <CategoryItem
          icon={User}
          label="Kişisel"
          active={personalActive}
          accent="violet"
          onClick={() => {
            onSelectCategory(personalActive ? null : "kişisel");
            onCloseMobile();
          }}
        />

        <CategoryItem
          icon={GraduationCap}
          label="Okul"
          active={schoolActive}
          accent="sky"
          onClick={() => {
            onSelectCategory(schoolActive ? null : "okul");
            onCloseMobile();
          }}
        />

        <CategoryItem
          icon={FileText}
          label="Yüklü Belgeler"
          badge={totalDocuments > 0 ? String(totalDocuments) : undefined}
          accent="amber"
          onClick={() => {
            onCloseMobile();
            onOpenDocuments();
          }}
        />

        <CategoryItem
          icon={CheckSquare}
          label="To-Do List"
          active={plannerVisible}
          accent="emerald"
          onClick={() => {
            onCloseMobile();
            onToggleTodoList();
          }}
        />
      </nav>

      {/* Ayırıcı */}
      <div className="my-4 border-t border-white/[0.07]" />

      {/* Son Sohbetler */}
      <section className="flex min-h-0 flex-1 flex-col">
        <p className="px-3 pb-2 text-[11px] font-medium text-zinc-500">
          Son Sohbetler
        </p>

        <div className="flex-1 space-y-0.5 overflow-y-auto pr-0.5">
          {sessions.length === 0 ? (
            <p className="px-3 py-2 text-xs leading-relaxed text-zinc-600">
              Henüz sohbet yok. Bir mesaj yazdığında burada başlığıyla
              listelenir.
            </p>
          ) : (
            <AnimatePresence initial={false}>
              {sessions.map((session) => {
                const isActive = session.id === activeSessionId;
                const isEditing = editingId === session.id;
                return (
                  <div
                    key={session.id}
                    className={`group flex items-center gap-1 rounded-full pr-1 transition-colors ${
                      isActive
                        ? "bg-white/[0.1] text-white"
                        : "text-zinc-400 hover:bg-white/[0.05] hover:text-zinc-100"
                    }`}
                  >
                    {isEditing ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          commitRename();
                        }}
                        className="flex min-w-0 flex-1 items-center gap-1 px-2.5 py-1"
                      >
                        <input
                          autoFocus
                          value={editingTitle}
                          onChange={(e) => setEditingTitle(e.target.value)}
                          onBlur={commitRename}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") {
                              setEditingId(null);
                              setEditingTitle("");
                            }
                          }}
                          className="min-w-0 flex-1 rounded-md border border-white/20 bg-black/50 px-2 py-0.5 text-xs text-white focus:outline-none"
                        />
                        <button
                          type="submit"
                          aria-label="Kaydet"
                          className="rounded-full p-1 text-emerald-400 hover:bg-white/10"
                        >
                          <Check className="h-3 w-3" />
                        </button>
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            onSelectSession(session.id);
                            onCloseMobile();
                          }}
                          title={session.title}
                          className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2 text-left text-xs"
                        >
                          <MessageSquare
                            className={`h-3.5 w-3.5 shrink-0 ${
                              isActive ? "text-zinc-200" : "text-zinc-500"
                            }`}
                          />
                          <span className="truncate font-medium">
                            {session.title}
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setEditingId(session.id);
                            setEditingTitle(session.title);
                          }}
                          aria-label={`${session.title} başlığını düzenle`}
                          className="shrink-0 rounded-full p-1 text-zinc-500 opacity-0 transition-all hover:bg-white/[0.08] hover:text-zinc-100 focus:opacity-100 group-hover:opacity-100"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onDeleteSession(session.id);
                          }}
                          aria-label={`${session.title} sohbetini sil`}
                          className="shrink-0 rounded-full p-1 text-zinc-500 opacity-0 transition-all hover:bg-white/[0.08] hover:text-rose-300 focus:opacity-100 group-hover:opacity-100"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </>
                    )}
                  </div>
                );
              })}
            </AnimatePresence>
          )}
        </div>
      </section>
    </div>
  );
}

function CategoryItem({
  icon: Icon,
  label,
  active = false,
  badge,
  accent,
  onClick,
}: {
  icon: typeof User;
  label: string;
  active?: boolean;
  badge?: string;
  accent: "violet" | "sky" | "amber" | "emerald";
  onClick: () => void;
}) {
  const iconTone = {
    violet: active
      ? "text-violet-300"
      : "text-zinc-400 group-hover:text-violet-300",
    sky: active ? "text-sky-300" : "text-zinc-400 group-hover:text-sky-300",
    amber: active
      ? "text-amber-300"
      : "text-zinc-400 group-hover:text-amber-300",
    emerald: active
      ? "text-emerald-300"
      : "text-zinc-400 group-hover:text-emerald-300",
  }[accent];

  return (
    <button
      type="button"
      onClick={onClick}
      className={`group flex w-full items-center justify-between rounded-full px-3 py-2 text-left text-xs font-medium transition-colors ${
        active
          ? "bg-white/[0.09] text-white"
          : "text-zinc-300 hover:bg-white/[0.05] hover:text-white"
      }`}
    >
      <span className="flex items-center gap-2.5">
        <Icon className={`h-4 w-4 transition-colors ${iconTone}`} />
        <span>{label}</span>
      </span>
      {badge && (
        <span className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[10px] text-zinc-400">
          {badge}
        </span>
      )}
    </button>
  );
}

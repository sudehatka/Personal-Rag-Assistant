"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Calendar, Check, Clock, FileText, Trash2, X } from "lucide-react";
import type { EventColor, PlannerTask } from "@/lib/types";
import { addOneHour, EVENT_COLOR_LIST } from "./calendarUtils";

export interface EventDraft {
  id?: string;
  title: string;
  date: string;
  start_time: string;
  end_time: string;
  all_day: boolean;
  color: EventColor;
  notes: string;
  done: boolean;
}

interface EventEditorModalProps {
  open: boolean;
  initial: EventDraft | null;
  saving?: boolean;
  onClose: () => void;
  onSave: (draft: EventDraft) => Promise<void>;
  onDelete?: (id: string) => Promise<void>;
}

export function eventToDraft(ev: PlannerTask): EventDraft {
  return {
    id: ev.id,
    title: ev.title,
    date: ev.date,
    start_time: ev.start_time ?? "09:00",
    end_time: ev.end_time ?? addOneHour(ev.start_time ?? "09:00"),
    all_day: ev.all_day,
    color: ev.color ?? "sky",
    notes: ev.notes ?? "",
    done: ev.done,
  };
}

export function EventEditorModal({
  open,
  initial,
  saving = false,
  onClose,
  onSave,
  onDelete,
}: EventEditorModalProps) {
  const [form, setForm] = useState<EventDraft | null>(initial);

  useEffect(() => {
    setForm(initial);
  }, [initial]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !form) return null;

  const isEdit = Boolean(form.id);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.title.trim() || saving) return;
    await onSave(form);
  };

  return (
    <AnimatePresence>
      <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
          className="fixed inset-0 bg-black/70 backdrop-blur-sm"
        />

        <motion.form
          initial={{ opacity: 0, scale: 0.96, y: 8 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={{ opacity: 0, scale: 0.96, y: 8 }}
          transition={{ duration: 0.16 }}
          onSubmit={handleSubmit}
          className="relative z-10 w-full max-w-md overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl"
        >
          {/* Üst çubuk */}
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-3">
            <span className="text-xs font-semibold text-zinc-200">
              {isEdit ? "Etkinliği Düzenle" : "Yeni Takvim Etkinliği"}
            </span>
            <button
              type="button"
              onClick={onClose}
              aria-label="Kapat"
              className="rounded-lg p-1 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="space-y-3.5 p-4">
            {/* Başlık */}
            <div>
              <input
                autoFocus
                required
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                placeholder="Başlık ekle (örn. Calculus çalış, Spora git…)"
                className="w-full border-b border-white/15 bg-transparent pb-2 text-base font-medium text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-400 focus:outline-none"
              />
            </div>

            {/* Tarih & Tüm Gün */}
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex flex-1 items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-zinc-200">
                <Calendar className="h-3.5 w-3.5 text-zinc-400" />
                <input
                  type="date"
                  required
                  value={form.date}
                  onChange={(e) => setForm({ ...form, date: e.target.value })}
                  className="w-full bg-transparent text-xs text-zinc-100 focus:outline-none [color-scheme:dark]"
                />
              </label>

              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-zinc-300">
                <input
                  type="checkbox"
                  checked={form.all_day}
                  onChange={(e) =>
                    setForm({ ...form, all_day: e.target.checked })
                  }
                  className="h-3.5 w-3.5 rounded accent-indigo-400"
                />
                Tüm gün
              </label>
            </div>

            {/* Başlangıç - Bitiş saati */}
            {!form.all_day && (
              <div className="flex items-center gap-2">
                <div className="flex flex-1 items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2">
                  <Clock className="h-3.5 w-3.5 text-zinc-400" />
                  <input
                    type="time"
                    value={form.start_time}
                    onChange={(e) => {
                      const nextStart = e.target.value;
                      setForm({
                        ...form,
                        start_time: nextStart,
                        end_time:
                          form.end_time <= nextStart
                            ? addOneHour(nextStart)
                            : form.end_time,
                      });
                    }}
                    className="w-full bg-transparent text-xs text-zinc-100 focus:outline-none [color-scheme:dark]"
                  />
                </div>
                <span className="text-xs text-zinc-500">—</span>
                <div className="flex flex-1 items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2">
                  <input
                    type="time"
                    value={form.end_time}
                    onChange={(e) =>
                      setForm({ ...form, end_time: e.target.value })
                    }
                    className="w-full bg-transparent text-xs text-zinc-100 focus:outline-none [color-scheme:dark]"
                  />
                </div>
              </div>
            )}

            {/* Renk / Kategori seçimi */}
            <div>
              <p className="mb-1.5 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                Etiket Rengi
              </p>
              <div className="flex flex-wrap gap-1.5">
                {EVENT_COLOR_LIST.map((c) => {
                  const selected = form.color === c.id;
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setForm({ ...form, color: c.id })}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] transition-colors ${
                        selected
                          ? "border-white/30 bg-white/10 text-zinc-100"
                          : "border-white/[0.06] bg-white/[0.02] text-zinc-400 hover:border-white/15 hover:text-zinc-200"
                      }`}
                    >
                      <span className={`h-2.5 w-2.5 rounded-full ${c.dot}`} />
                      {c.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Notlar */}
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label
                  htmlFor="event-notes-textarea"
                  className="inline-flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-wider text-zinc-500"
                >
                  <FileText className="h-3 w-3" />
                  Not / Açıklama
                </label>
                <span className="text-[10px] tabular-nums text-zinc-600">
                  {form.notes.length}/2000
                </span>
              </div>
              <textarea
                id="event-notes-textarea"
                rows={4}
                maxLength={2000}
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                    e.preventDefault();
                    if (form.title.trim() && !saving) void onSave(form);
                  }
                }}
                placeholder="Detay, konum, yapılacak alt maddeler veya notlarını buraya yazıp istediğin zaman düzenleyebilirsin…"
                className="w-full resize-y rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs leading-relaxed text-zinc-200 placeholder:text-zinc-600 focus:border-indigo-400/60 focus:outline-none"
              />
            </div>

            {isEdit && (
              <button
                type="button"
                onClick={() => setForm({ ...form, done: !form.done })}
                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs transition-colors ${
                  form.done
                    ? "border-emerald-400/40 bg-emerald-500/15 text-emerald-200"
                    : "border-white/10 bg-white/[0.02] text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <Check className="h-3.5 w-3.5" />
                {form.done ? "Tamamlandı" : "Tamamlandı olarak işaretle"}
              </button>
            )}
          </div>

          {/* Alt işlem butonları */}
          <div className="flex items-center justify-between border-t border-white/10 bg-white/[0.02] px-4 py-3">
            {isEdit && onDelete && form.id ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => form.id && void onDelete(form.id)}
                className="inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs text-rose-400 transition-colors hover:bg-rose-500/10"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Sil
              </button>
            ) : (
              <span />
            )}

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl px-3 py-1.5 text-xs text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
              >
                Vazgeç
              </button>
              <button
                type="submit"
                disabled={!form.title.trim() || saving}
                className="rounded-xl bg-zinc-100 px-4 py-1.5 text-xs font-semibold text-zinc-950 transition-colors hover:bg-white disabled:opacity-40"
              >
                {saving ? "Kaydediliyor…" : "Kaydet"}
              </button>
            </div>
          </div>
        </motion.form>
      </div>
    </AnimatePresence>
  );
}

"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  FileText,
  List,
  Maximize2,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  createCalendarEvent,
  deletePlannerTask,
  fetchCalendarRange,
  updateCalendarEvent,
} from "@/lib/api";
import type { PlannerTask } from "@/lib/types";
import {
  addOneHour,
  END_HOUR,
  EVENT_COLORS,
  formatHour,
  formatLongDateTr,
  getMonthGridDays,
  HOURS,
  layoutTimedEvents,
  MONTHS_TR,
  START_HOUR,
  toIsoDate,
  WEEKDAYS_SHORT_TR,
} from "./calendarUtils";
import {
  EventEditorModal,
  eventToDraft,
  type EventDraft,
} from "./EventEditorModal";
import { FullCalendarModal } from "./FullCalendarModal";

interface CalendarWidgetProps {
  refreshKey: number;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const COMPACT_HOUR_PX = 34;
const COMPACT_GRID_HEIGHT = HOURS.length * COMPACT_HOUR_PX;

export function CalendarWidget({ refreshKey, onNotify }: CalendarWidgetProps) {
  const [selectedDate, setSelectedDate] = useState<Date>(() => new Date());
  const [viewMonth, setViewMonth] = useState<Date>(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const [subMode, setSubMode] = useState<"agenda" | "timeline">("agenda");
  const [fullOpen, setFullOpen] = useState(false);

  const [events, setEvents] = useState<PlannerTask[]>([]);
  const [extraRange, setExtraRange] = useState<{
    start: string;
    end: string;
  } | null>(null);
  const [loading, setLoading] = useState(true);

  const [quickDraft, setQuickDraft] = useState("");
  const [addingQuick, setAddingQuick] = useState(false);

  const [editorOpen, setEditorOpen] = useState(false);
  const [editorInitial, setEditorInitial] = useState<EventDraft | null>(null);
  const [savingEditor, setSavingEditor] = useState(false);

  const todayIso = toIsoDate(new Date());
  const selectedIso = toIsoDate(selectedDate);

  const monthDays = useMemo(
    () => getMonthGridDays(viewMonth.getFullYear(), viewMonth.getMonth()),
    [viewMonth]
  );

  // Yükleme aralığı: görünür ay (42 gün) + tam ekran modal genişlik aralığı
  const rangeBounds = useMemo(() => {
    const mStart = toIsoDate(monthDays[0]);
    const mEnd = toIsoDate(monthDays[monthDays.length - 1]);
    if (!extraRange) return { start: mStart, end: mEnd };
    return {
      start: extraRange.start < mStart ? extraRange.start : mStart,
      end: extraRange.end > mEnd ? extraRange.end : mEnd,
    };
  }, [monthDays, extraRange]);

  const loadRange = useCallback(async () => {
    try {
      const res = await fetchCalendarRange(rangeBounds.start, rangeBounds.end);
      setEvents(res.events);
    } catch {
      // Backend kapalıyken mevcut etkinlikleri koru
    } finally {
      setLoading(false);
    }
  }, [rangeBounds.start, rangeBounds.end]);

  useEffect(() => {
    void loadRange();
  }, [loadRange, refreshKey]);

  const handleRangeNeeded = useCallback((start: string, end: string) => {
    setExtraRange((prev) =>
      prev && prev.start === start && prev.end === end ? prev : { start, end }
    );
  }, []);

  const eventsByDate = useMemo(() => {
    const map = new Map<string, PlannerTask[]>();
    for (const ev of events) {
      const arr = map.get(ev.date) ?? [];
      arr.push(ev);
      map.set(ev.date, arr);
    }
    return map;
  }, [events]);

  const selectedDayEvents = useMemo(
    () => eventsByDate.get(selectedIso) ?? [],
    [eventsByDate, selectedIso]
  );

  const allDayEvents = useMemo(
    () => selectedDayEvents.filter((e) => e.all_day || !e.start_time),
    [selectedDayEvents]
  );

  const timedEvents = useMemo(
    () => selectedDayEvents.filter((e) => !e.all_day && Boolean(e.start_time)),
    [selectedDayEvents]
  );

  const nowTopPct = useMemo(() => {
    const now = new Date();
    const mins = now.getHours() * 60 + now.getMinutes();
    const minM = START_HOUR * 60;
    const maxM = END_HOUR * 60;
    if (mins < minM || mins > maxM) return null;
    return ((mins - minM) / (maxM - minM)) * 100;
  }, []);

  const openCreateModal = useCallback(
    (dateIso: string, startTime?: string, allDay?: boolean) => {
      const isAllDay = allDay ?? !startTime;
      const start = startTime ?? "09:00";
      setEditorInitial({
        title: "",
        date: dateIso,
        start_time: start,
        end_time: addOneHour(start),
        all_day: isAllDay,
        color: "indigo",
        notes: "",
        done: false,
      });
      setEditorOpen(true);
    },
    []
  );

  const openEditModal = useCallback((ev: PlannerTask) => {
    setEditorInitial(eventToDraft(ev));
    setEditorOpen(true);
  }, []);

  const handleSelectDate = useCallback((d: Date) => {
    setSelectedDate(d);
    setViewMonth(new Date(d.getFullYear(), d.getMonth(), 1));
  }, []);

  const handleQuickAdd = async () => {
    const text = quickDraft.trim();
    if (!text || addingQuick) return;
    setAddingQuick(true);
    try {
      const res = await createCalendarEvent({
        title: text,
        date: selectedIso,
        scope: "day",
        parse: true,
      });
      setQuickDraft("");
      // Yeni eklenen tarih farklı bir günse oraya odaklan
      if (res.task.date !== selectedIso) {
        const [y, m, d] = res.task.date.split("-").map(Number);
        handleSelectDate(new Date(y, (m || 1) - 1, d || 1));
      }
      await loadRange();
      onNotify({
        variant: res.created ? "success" : "warning",
        title: res.created ? "Takvime eklendi" : "Zaten takvimde",
        description: `${res.task.title}${res.task.start_time ? ` · ${res.task.start_time}` : ""}`,
      });
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Etkinlik eklenemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
    } finally {
      setAddingQuick(false);
    }
  };

  const handleSaveEditor = async (draft: EventDraft) => {
    setSavingEditor(true);
    try {
      if (draft.id) {
        await updateCalendarEvent(draft.id, {
          title: draft.title.trim(),
          date: draft.date,
          all_day: draft.all_day,
          start_time: draft.all_day ? "" : draft.start_time,
          end_time: draft.all_day ? "" : draft.end_time,
          color: draft.color,
          notes: draft.notes,
          done: draft.done,
        });
        onNotify({
          variant: "success",
          title: "Etkinlik güncellendi",
          description: draft.title.trim(),
        });
      } else {
        await createCalendarEvent({
          title: draft.title.trim(),
          date: draft.date,
          scope: "day",
          all_day: draft.all_day,
          start_time: draft.all_day ? null : draft.start_time,
          end_time: draft.all_day ? null : draft.end_time,
          color: draft.color,
          notes: draft.notes,
          parse: false,
        });
        onNotify({
          variant: "success",
          title: "Takvime eklendi",
          description: draft.title.trim(),
        });
      }
      setEditorOpen(false);
      if (draft.date && draft.date !== selectedIso) {
        const [y, m, d] = draft.date.split("-").map(Number);
        handleSelectDate(new Date(y, (m || 1) - 1, d || 1));
      }
      await loadRange();
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Kaydedilemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
    } finally {
      setSavingEditor(false);
    }
  };

  const handleDelete = async (id: string) => {
    setSavingEditor(true);
    try {
      await deletePlannerTask(id);
      setEditorOpen(false);
      await loadRange();
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Silinemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
    } finally {
      setSavingEditor(false);
    }
  };

  const handleToggleDone = useCallback(
    async (ev: PlannerTask) => {
      const nextDone = !ev.done;
      setEvents((prev) =>
        prev.map((item) =>
          item.id === ev.id ? { ...item, done: nextDone } : item
        )
      );
      try {
        await updateCalendarEvent(ev.id, { done: nextDone });
      } catch {
        void loadRange();
      }
    },
    [loadRange]
  );

  const shiftMonth = (delta: -1 | 1) => {
    setViewMonth(
      (prev) => new Date(prev.getFullYear(), prev.getMonth() + delta, 1)
    );
  };

  return (
    <section className="mt-4 flex min-h-0 flex-1 flex-col">
      {/* Mini Takvim Üst Satırı */}
      <div className="mb-2 flex items-center justify-between gap-1">
        <div className="flex items-center gap-1">
          <h2 className="text-xs font-semibold tracking-tight text-zinc-100">
            {MONTHS_TR[viewMonth.getMonth()]} {viewMonth.getFullYear()}
          </h2>
          <button
            type="button"
            onClick={() => shiftMonth(-1)}
            aria-label="Önceki ay"
            className="rounded-md p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => shiftMonth(1)}
            aria-label="Sonraki ay"
            className="rounded-md p-1 text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => handleSelectDate(new Date())}
            className="rounded-md px-1.5 py-0.5 text-[10px] font-medium text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
          >
            Bugün
          </button>
          <button
            type="button"
            onClick={() => openCreateModal(selectedIso, "09:00", false)}
            title="Yeni etkinlik"
            aria-label="Yeni etkinlik ekle"
            className="rounded-md p-1 text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-100"
          >
            <Plus className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setFullOpen(true)}
            title="Tam Google Calendar görünümünü aç"
            aria-label="Tam takvim görünümü"
            className="rounded-md p-1 text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-indigo-300"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Minimalist Aylık Izgara */}
      <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-2">
        <div className="mb-1 grid grid-cols-7 text-center">
          {WEEKDAYS_SHORT_TR.map((d) => (
            <span
              key={d}
              className="text-[10px] font-medium text-zinc-500"
            >
              {d}
            </span>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-y-0.5">
          {monthDays.map((day) => {
            const iso = toIsoDate(day);
            const inMonth = day.getMonth() === viewMonth.getMonth();
            const isToday = iso === todayIso;
            const isSelected = iso === selectedIso;
            const dayEvents = eventsByDate.get(iso) ?? [];

            return (
              <button
                key={iso}
                type="button"
                onClick={() => handleSelectDate(day)}
                className={`relative flex h-8 flex-col items-center justify-center rounded-lg text-[11px] tabular-nums transition-colors ${
                  isSelected
                    ? "bg-zinc-100 font-semibold text-zinc-950"
                    : isToday
                      ? "bg-indigo-500/20 font-semibold text-indigo-300 ring-1 ring-inset ring-indigo-400/50"
                      : inMonth
                        ? "text-zinc-300 hover:bg-white/[0.06]"
                        : "text-zinc-600 hover:bg-white/[0.04]"
                }`}
              >
                <span>{day.getDate()}</span>
                {dayEvents.length > 0 && (
                  <span className="mt-0.5 flex items-center gap-0.5">
                    {dayEvents.slice(0, 3).map((ev) => {
                      const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                      return (
                        <span
                          key={ev.id}
                          className={`h-1 w-1 rounded-full ${
                            isSelected ? "bg-zinc-900" : style.dot
                          }`}
                        />
                      );
                    })}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Seçili Gün Başlığı + Liste / Saatlik Anahtarı */}
      <div className="mt-3.5 flex items-center justify-between gap-2">
        <p className="truncate text-xs font-medium text-zinc-200">
          {formatLongDateTr(selectedDate)}
        </p>
        <div className="flex shrink-0 items-center rounded-lg border border-white/10 bg-white/[0.02] p-0.5">
          <button
            type="button"
            onClick={() => setSubMode("agenda")}
            title="Ajanda listesi"
            className={`rounded-md p-1 transition-colors ${
              subMode === "agenda"
                ? "bg-white/10 text-zinc-100"
                : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            <List className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={() => setSubMode("timeline")}
            title="Saatlik zaman çizelgesi"
            className={`rounded-md p-1 transition-colors ${
              subMode === "timeline"
                ? "bg-white/10 text-zinc-100"
                : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            <Clock className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Hızlı doğal dil ekleme kutusu */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void handleQuickAdd();
        }}
        className="mt-2 flex items-center gap-2 rounded-xl border border-white/10 bg-zinc-900/60 px-2.5 py-1.5 focus-within:border-white/25"
      >
        <Plus className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
        <input
          value={quickDraft}
          onChange={(e) => setQuickDraft(e.target.value)}
          disabled={addingQuick}
          placeholder='Ekle… (örn. "17:00-18:30 spor")'
          className="min-w-0 flex-1 bg-transparent text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
        />
      </form>

      {/* Seçili Gün İçeriği */}
      <div className="mt-2.5 min-h-0 flex-1 overflow-y-auto pb-2">
        {loading && events.length === 0 ? (
          <div className="space-y-1.5">
            {[0, 1].map((i) => (
              <div
                key={i}
                className="h-10 animate-pulse rounded-xl bg-white/[0.03]"
              />
            ))}
          </div>
        ) : subMode === "agenda" ? (
          selectedDayEvents.length === 0 ? (
            <button
              type="button"
              onClick={() => openCreateModal(selectedIso, "09:00", false)}
              className="w-full rounded-xl border border-dashed border-white/10 px-3 py-5 text-center transition-colors hover:border-white/20 hover:bg-white/[0.02]"
            >
              <p className="text-xs text-zinc-400">Bu gün boş</p>
              <p className="mt-0.5 text-[10px] text-zinc-600">
                Etkinlik eklemek için tıkla veya yukarıya yaz
              </p>
            </button>
          ) : (
            <div className="space-y-1.5">
              {/* Tüm gün çipleri */}
              {allDayEvents.map((ev) => {
                const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                return (
                  <div
                    key={ev.id}
                    onClick={() => openEditModal(ev)}
                    className={`group flex cursor-pointer items-start gap-2 rounded-xl border px-2.5 py-2 transition-colors ${style.block} ${
                      ev.done ? "opacity-50" : ""
                    }`}
                  >
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleToggleDone(ev);
                      }}
                      aria-label="Tamamlandı"
                      className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-md border transition-colors ${
                        ev.done
                          ? "border-emerald-400 bg-emerald-400 text-zinc-950"
                          : "border-white/30 hover:border-white/60"
                      }`}
                    >
                      {ev.done && <Check className="h-3 w-3" strokeWidth={3} />}
                    </button>
                    <div className="min-w-0 flex-1">
                      <p
                        className={`truncate text-xs font-medium ${
                          ev.done ? "line-through" : ""
                        }`}
                      >
                        {ev.title}
                      </p>
                      <p className="text-[10px] opacity-70">Tüm gün</p>
                      {ev.notes && (
                        <p className="mt-1 line-clamp-2 flex items-start gap-1 text-[10px] opacity-80">
                          <FileText className="mt-0.5 h-2.5 w-2.5 shrink-0" />
                          <span className="break-words">{ev.notes}</span>
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5 opacity-60 transition-opacity group-hover:opacity-100">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openEditModal(ev);
                        }}
                        title="Düzenle"
                        aria-label="Notu düzenle"
                        className="rounded-md p-1 transition-colors hover:bg-black/25"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDelete(ev.id);
                        }}
                        title="Sil"
                        aria-label="Notu sil"
                        className="rounded-md p-1 transition-colors hover:bg-rose-500/25 hover:text-rose-200"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })}

              {/* Saatli etkinlikler */}
              {timedEvents.map((ev) => {
                const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                return (
                  <div
                    key={ev.id}
                    onClick={() => openEditModal(ev)}
                    className={`group flex cursor-pointer items-stretch gap-2 rounded-xl border border-white/[0.07] bg-white/[0.025] px-2.5 py-2 transition-colors hover:border-white/15 hover:bg-white/[0.04] ${
                      ev.done ? "opacity-50" : ""
                    }`}
                  >
                    <span
                      className={`w-1 shrink-0 rounded-full ${style.bar}`}
                    />
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleToggleDone(ev);
                      }}
                      aria-label="Tamamlandı"
                      className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-md border transition-colors ${
                        ev.done
                          ? "border-emerald-400 bg-emerald-400 text-zinc-950"
                          : "border-white/25 hover:border-white/55"
                      }`}
                    >
                      {ev.done && <Check className="h-3 w-3" strokeWidth={3} />}
                    </button>
                    <div className="min-w-0 flex-1">
                      <p
                        className={`truncate text-xs font-medium text-zinc-100 ${
                          ev.done ? "line-through text-zinc-500" : ""
                        }`}
                      >
                        {ev.title}
                      </p>
                      <p className="mt-0.5 text-[10px] tabular-nums text-zinc-400">
                        {ev.start_time} –{" "}
                        {ev.end_time ?? addOneHour(ev.start_time ?? "09:00")}
                      </p>
                      {ev.notes && (
                        <p className="mt-1 line-clamp-2 flex items-start gap-1 text-[10px] text-zinc-400">
                          <FileText className="mt-0.5 h-2.5 w-2.5 shrink-0 text-zinc-500" />
                          <span className="break-words">{ev.notes}</span>
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 items-start gap-0.5 text-zinc-500 opacity-60 transition-opacity group-hover:opacity-100">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openEditModal(ev);
                        }}
                        title="Düzenle"
                        aria-label="Etkinliği düzenle"
                        className="rounded-md p-1 transition-colors hover:bg-white/[0.08] hover:text-zinc-100"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDelete(ev.id);
                        }}
                        title="Sil"
                        aria-label="Etkinliği sil"
                        className="rounded-md p-1 transition-colors hover:bg-rose-500/15 hover:text-rose-300"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )
        ) : (
          /* Kompakt Saatlik Google Calendar Çizelgesi */
          <div className="rounded-xl border border-white/10 bg-white/[0.015] p-1.5">
            {allDayEvents.length > 0 && (
              <div className="mb-1.5 space-y-1 border-b border-white/[0.06] pb-1.5">
                {allDayEvents.map((ev) => {
                  const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                  return (
                    <button
                      key={ev.id}
                      type="button"
                      onClick={() => openEditModal(ev)}
                      className={`flex w-full items-center justify-between truncate rounded-md border px-2 py-0.5 text-left text-[10px] font-medium ${style.chip}`}
                    >
                      <span className="truncate">{ev.title}</span>
                      <span className="shrink-0 text-[9px] opacity-70">
                        Tüm gün
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            <div
              className="relative grid"
              style={{
                gridTemplateColumns: "38px 1fr",
                height: `${COMPACT_GRID_HEIGHT}px`,
              }}
            >
              <div className="relative border-r border-white/[0.06]">
                {HOURS.map((h, i) => (
                  <span
                    key={h}
                    style={{ top: `${i * COMPACT_HOUR_PX}px` }}
                    className="absolute right-1.5 -translate-y-1.5 text-[9px] tabular-nums text-zinc-500"
                  >
                    {i > 0 ? formatHour(h) : ""}
                  </span>
                ))}
              </div>

              <div className="relative">
                {HOURS.map((h, i) => (
                  <button
                    key={h}
                    type="button"
                    onClick={() =>
                      openCreateModal(selectedIso, formatHour(h), false)
                    }
                    style={{
                      top: `${i * COMPACT_HOUR_PX}px`,
                      height: `${COMPACT_HOUR_PX}px`,
                    }}
                    title={`${formatHour(h)} için etkinlik ekle`}
                    className="absolute left-0 right-0 border-b border-white/[0.05] hover:bg-indigo-500/[0.06]"
                  />
                ))}

                {selectedIso === todayIso && nowTopPct !== null && (
                  <div
                    style={{ top: `${nowTopPct}%` }}
                    className="pointer-events-none absolute left-0 right-0 z-20 flex items-center"
                  >
                    <span className="-ml-1 h-1.5 w-1.5 rounded-full bg-rose-500" />
                    <div className="h-[1px] flex-1 bg-rose-500" />
                  </div>
                )}

                {layoutTimedEvents(timedEvents).map(
                  ({ event, topPct, heightPct, col, totalCols }) => {
                    const style = EVENT_COLORS[event.color] ?? EVENT_COLORS.sky;
                    const widthPct = 100 / totalCols;
                    const leftPct = col * widthPct;
                    return (
                      <button
                        key={event.id}
                        type="button"
                        onClick={() => openEditModal(event)}
                        style={{
                          top: `${topPct}%`,
                          height: `${heightPct}%`,
                          left: `calc(${leftPct}% + 2px)`,
                          width: `calc(${widthPct}% - 4px)`,
                        }}
                        className={`absolute z-10 overflow-hidden rounded-md border px-1.5 py-0.5 text-left ${style.block} ${
                          event.done ? "opacity-50" : ""
                        }`}
                      >
                        <p className="truncate text-[10px] font-semibold leading-tight">
                          {event.title}
                        </p>
                        <p className="truncate text-[9px] tabular-nums opacity-80">
                          {event.start_time}
                        </p>
                      </button>
                    );
                  }
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Tam Ekran Google Calendar Modalı */}
      <FullCalendarModal
        open={fullOpen}
        selectedDate={selectedDate}
        events={events}
        onClose={() => setFullOpen(false)}
        onSelectDate={handleSelectDate}
        onRangeNeeded={handleRangeNeeded}
        onCreateAt={openCreateModal}
        onEditEvent={openEditModal}
        onToggleDone={(ev) => void handleToggleDone(ev)}
      />

      {/* Etkinlik Oluşturma / Düzenleme Modalı */}
      <EventEditorModal
        open={editorOpen}
        initial={editorInitial}
        saving={savingEditor}
        onClose={() => setEditorOpen(false)}
        onSave={handleSaveEditor}
        onDelete={handleDelete}
      />
    </section>
  );
}

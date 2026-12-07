"use client";

import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Calendar as CalendarIcon,
  Check,
  ChevronLeft,
  ChevronRight,
  FileText,
  Pencil,
  Plus,
  X,
} from "lucide-react";
import type { PlannerTask } from "@/lib/types";
import {
  addDays,
  addOneHour,
  END_HOUR,
  EVENT_COLORS,
  formatHour,
  formatLongDateTr,
  getMonthGridDays,
  getWeekDays,
  HOURS,
  layoutTimedEvents,
  mondayIndex,
  MONTHS_TR,
  START_HOUR,
  toIsoDate,
  WEEKDAYS_SHORT_TR,
  WEEKDAYS_TR,
} from "./calendarUtils";

export type FullCalendarMode = "day" | "week" | "month";

interface FullCalendarModalProps {
  open: boolean;
  selectedDate: Date;
  events: PlannerTask[];
  onClose: () => void;
  onSelectDate: (d: Date) => void;
  onRangeNeeded: (startIso: string, endIso: string) => void;
  onCreateAt: (dateIso: string, startTime?: string, allDay?: boolean) => void;
  onEditEvent: (ev: PlannerTask) => void;
  onToggleDone: (ev: PlannerTask) => void;
}

const HOUR_ROW_PX = 52;
const GRID_HEIGHT_PX = HOURS.length * HOUR_ROW_PX;

function useNowMinutes(): number {
  const [mins, setMins] = useState(() => {
    const now = new Date();
    return now.getHours() * 60 + now.getMinutes();
  });
  useEffect(() => {
    const id = setInterval(() => {
      const now = new Date();
      setMins(now.getHours() * 60 + now.getMinutes());
    }, 60 * 1000);
    return () => clearInterval(id);
  }, []);
  return mins;
}

export function FullCalendarModal({
  open,
  selectedDate,
  events,
  onClose,
  onSelectDate,
  onRangeNeeded,
  onCreateAt,
  onEditEvent,
  onToggleDone,
}: FullCalendarModalProps) {
  const [mode, setMode] = useState<FullCalendarMode>("week");
  const nowMinutes = useNowMinutes();
  const todayIso = toIsoDate(new Date());

  // Görünüme göre gereken tarih aralığını bildir
  useEffect(() => {
    if (!open) return;
    if (mode === "month") {
      const days = getMonthGridDays(
        selectedDate.getFullYear(),
        selectedDate.getMonth()
      );
      onRangeNeeded(toIsoDate(days[0]), toIsoDate(days[days.length - 1]));
    } else if (mode === "week") {
      const days = getWeekDays(selectedDate);
      onRangeNeeded(toIsoDate(days[0]), toIsoDate(days[6]));
    } else {
      const iso = toIsoDate(selectedDate);
      onRangeNeeded(iso, iso);
    }
  }, [open, mode, selectedDate, onRangeNeeded]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const eventsByDate = useMemo(() => {
    const map = new Map<string, PlannerTask[]>();
    for (const ev of events) {
      const arr = map.get(ev.date) ?? [];
      arr.push(ev);
      map.set(ev.date, arr);
    }
    return map;
  }, [events]);

  const navigate = (dir: -1 | 1) => {
    if (mode === "day") {
      onSelectDate(addDays(selectedDate, dir));
    } else if (mode === "week") {
      onSelectDate(addDays(selectedDate, dir * 7));
    } else {
      onSelectDate(
        new Date(selectedDate.getFullYear(), selectedDate.getMonth() + dir, 1)
      );
    }
  };

  const titleLabel = useMemo(() => {
    if (mode === "day") return formatLongDateTr(selectedDate);
    if (mode === "month") {
      return `${MONTHS_TR[selectedDate.getMonth()]} ${selectedDate.getFullYear()}`;
    }
    const wk = getWeekDays(selectedDate);
    const a = wk[0];
    const b = wk[6];
    if (a.getMonth() === b.getMonth()) {
      return `${a.getDate()}–${b.getDate()} ${MONTHS_TR[a.getMonth()]} ${a.getFullYear()}`;
    }
    return `${a.getDate()} ${MONTHS_TR[a.getMonth()]} – ${b.getDate()} ${MONTHS_TR[b.getMonth()]} ${b.getFullYear()}`;
  }, [mode, selectedDate]);

  const nowTopPct = useMemo(() => {
    const minM = START_HOUR * 60;
    const maxM = END_HOUR * 60;
    if (nowMinutes < minM || nowMinutes > maxM) return null;
    return ((nowMinutes - minM) / (maxM - minM)) * 100;
  }, [nowMinutes]);

  if (!open) return null;

  const weekColumns = mode === "week" ? getWeekDays(selectedDate) : [selectedDate];
  const monthDays = getMonthGridDays(
    selectedDate.getFullYear(),
    selectedDate.getMonth()
  );

  return (
    <AnimatePresence>
      <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6">
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
          className="fixed inset-0 bg-black/75 backdrop-blur-sm"
        />

        <motion.div
          initial={{ opacity: 0, scale: 0.97, y: 10 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={{ opacity: 0, scale: 0.97, y: 10 }}
          transition={{ duration: 0.18 }}
          className="relative z-10 flex h-[88vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl"
        >
          {/* Google Calendar Üst Araç Çubuğu */}
          <header className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 px-4 py-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-indigo-500/20 text-indigo-300">
                <CalendarIcon className="h-4 w-4" />
              </div>
              <button
                type="button"
                onClick={() => onSelectDate(new Date())}
                className="rounded-lg border border-white/15 bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-zinc-200 transition-colors hover:bg-white/[0.08]"
              >
                Bugün
              </button>
              <div className="flex items-center">
                <button
                  type="button"
                  onClick={() => navigate(-1)}
                  aria-label="Önceki"
                  className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => navigate(1)}
                  aria-label="Sonraki"
                  className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
              <h2 className="text-sm font-semibold tracking-tight text-zinc-100 sm:text-base">
                {titleLabel}
              </h2>
            </div>

            <div className="flex items-center gap-2">
              {/* Gün / Hafta / Ay */}
              <div className="grid grid-cols-3 rounded-xl border border-white/10 bg-white/[0.03] p-0.5 text-xs">
                {(
                  [
                    { id: "day", label: "Gün" },
                    { id: "week", label: "Hafta" },
                    { id: "month", label: "Ay" },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setMode(tab.id)}
                    className={`rounded-lg px-3 py-1 font-medium transition-colors ${
                      mode === tab.id
                        ? "bg-zinc-100 text-zinc-950"
                        : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <button
                type="button"
                onClick={() =>
                  onCreateAt(toIsoDate(selectedDate), "09:00", false)
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-indigo-400"
              >
                <Plus className="h-3.5 w-3.5" />
                Oluştur
              </button>

              <button
                type="button"
                onClick={onClose}
                aria-label="Takvimi kapat"
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </header>

          {/* Gövde */}
          {mode === "month" ? (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <div className="grid grid-cols-7 border-b border-white/10 bg-white/[0.02]">
                {WEEKDAYS_TR.map((dayName) => (
                  <div
                    key={dayName}
                    className="border-r border-white/[0.05] px-2 py-2 text-center text-[11px] font-medium text-zinc-400 last:border-r-0"
                  >
                    {dayName.slice(0, 3)}
                  </div>
                ))}
              </div>

              <div className="grid min-h-0 flex-1 grid-cols-7 grid-rows-6">
                {monthDays.map((day) => {
                  const iso = toIsoDate(day);
                  const isCurrentMonth =
                    day.getMonth() === selectedDate.getMonth();
                  const isToday = iso === todayIso;
                  const dayEvents = eventsByDate.get(iso) ?? [];

                  return (
                    <div
                      key={iso}
                      onClick={() => onCreateAt(iso, undefined, true)}
                      className={`group flex min-h-0 cursor-pointer flex-col border-b border-r border-white/[0.06] p-1.5 transition-colors hover:bg-white/[0.03] ${
                        isCurrentMonth ? "" : "bg-black/30 opacity-45"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectDate(day);
                            setMode("day");
                          }}
                          className={`flex h-6 w-6 items-center justify-center rounded-full text-xs font-medium transition-colors ${
                            isToday
                              ? "bg-indigo-500 text-white"
                              : "text-zinc-300 hover:bg-white/10"
                          }`}
                        >
                          {day.getDate()}
                        </button>
                      </div>

                      <div className="min-h-0 flex-1 space-y-1 overflow-y-auto">
                        {dayEvents.slice(0, 3).map((ev) => {
                          const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                          return (
                            <button
                              key={ev.id}
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onEditEvent(ev);
                              }}
                              className={`flex w-full items-center gap-1 truncate rounded-md border px-1.5 py-0.5 text-left text-[10px] font-medium transition-opacity ${style.chip} ${
                                ev.done ? "line-through opacity-50" : ""
                              }`}
                            >
                              {!ev.all_day && ev.start_time && (
                                <span className="shrink-0 tabular-nums opacity-80">
                                  {ev.start_time}
                                </span>
                              )}
                              <span className="truncate">{ev.title}</span>
                            </button>
                          );
                        })}
                        {dayEvents.length > 3 && (
                          <p className="px-1 text-[10px] text-zinc-500">
                            +{dayEvents.length - 3} daha
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            /* Gün / Hafta Google Calendar Saat Izgarası */
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              {/* Gün başlıkları + Tüm gün bandı */}
              <div className="border-b border-white/10 bg-zinc-950/90">
                <div
                  className="grid"
                  style={{
                    gridTemplateColumns: `56px repeat(${weekColumns.length}, minmax(0, 1fr))`,
                  }}
                >
                  <div className="border-r border-white/[0.06]" />
                  {weekColumns.map((day) => {
                    const iso = toIsoDate(day);
                    const isToday = iso === todayIso;
                    return (
                      <div
                        key={iso}
                        className="flex flex-col items-center border-r border-white/[0.06] py-2 last:border-r-0"
                      >
                        <span
                          className={`text-[10px] font-semibold uppercase tracking-wider ${
                            isToday ? "text-indigo-400" : "text-zinc-500"
                          }`}
                        >
                          {WEEKDAYS_SHORT_TR[mondayIndex(day)]}
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            onSelectDate(day);
                            if (mode === "week") setMode("day");
                          }}
                          className={`mt-0.5 flex h-7 w-7 items-center justify-center rounded-full text-sm font-semibold transition-colors ${
                            isToday
                              ? "bg-indigo-500 text-white"
                              : "text-zinc-200 hover:bg-white/10"
                          }`}
                        >
                          {day.getDate()}
                        </button>
                      </div>
                    );
                  })}
                </div>

                {/* Tüm Gün Etkinlikleri Satırı */}
                <div
                  className="grid border-t border-white/[0.06]"
                  style={{
                    gridTemplateColumns: `56px repeat(${weekColumns.length}, minmax(0, 1fr))`,
                  }}
                >
                  <div className="flex items-center justify-end border-r border-white/[0.06] pr-2 text-[9px] text-zinc-500">
                    Tüm gün
                  </div>
                  {weekColumns.map((day) => {
                    const iso = toIsoDate(day);
                    const allDayEvents = (eventsByDate.get(iso) ?? []).filter(
                      (e) => e.all_day || !e.start_time
                    );
                    return (
                      <div
                        key={iso}
                        onClick={() => onCreateAt(iso, undefined, true)}
                        className="min-h-[28px] cursor-pointer space-y-1 border-r border-white/[0.06] p-1 last:border-r-0 hover:bg-white/[0.02]"
                      >
                        {allDayEvents.map((ev) => {
                          const style = EVENT_COLORS[ev.color] ?? EVENT_COLORS.sky;
                          return (
                            <div
                              key={ev.id}
                              onClick={(e) => {
                                e.stopPropagation();
                                onEditEvent(ev);
                              }}
                              className={`flex items-center justify-between gap-1 truncate rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${style.chip} ${
                                ev.done ? "line-through opacity-50" : ""
                              }`}
                            >
                              <span className="truncate">{ev.title}</span>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onToggleDone(ev);
                                }}
                                aria-label="Tamamlandı"
                                className="shrink-0 opacity-70 hover:opacity-100"
                              >
                                <Check className="h-3 w-3" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Kaydırılabilir Saat Çizelgesi */}
              <div className="min-h-0 flex-1 overflow-y-auto">
                <div
                  className="grid"
                  style={{
                    gridTemplateColumns: `56px repeat(${weekColumns.length}, minmax(0, 1fr))`,
                    height: `${GRID_HEIGHT_PX}px`,
                  }}
                >
                  {/* Sol saat ekseni */}
                  <div className="relative border-r border-white/[0.06]">
                    {HOURS.map((h, i) => (
                      <div
                        key={h}
                        style={{ top: `${i * HOUR_ROW_PX}px` }}
                        className="absolute right-2 -translate-y-2 text-[10px] tabular-nums text-zinc-500"
                      >
                        {i > 0 ? formatHour(h) : ""}
                      </div>
                    ))}
                  </div>

                  {/* Gün sütunları */}
                  {weekColumns.map((day) => {
                    const iso = toIsoDate(day);
                    const isToday = iso === todayIso;
                    const laidOut = layoutTimedEvents(
                      eventsByDate.get(iso) ?? []
                    );

                    return (
                      <div
                        key={iso}
                        className="relative border-r border-white/[0.06] last:border-r-0"
                      >
                        {/* Tıklanabilir boş saat hücreleri */}
                        {HOURS.map((h, i) => (
                          <button
                            key={h}
                            type="button"
                            onClick={() =>
                              onCreateAt(iso, formatHour(h), false)
                            }
                            style={{
                              top: `${i * HOUR_ROW_PX}px`,
                              height: `${HOUR_ROW_PX}px`,
                            }}
                            title={`${iso} ${formatHour(h)} için etkinlik ekle`}
                            className="absolute left-0 right-0 border-b border-white/[0.05] transition-colors hover:bg-indigo-500/[0.06]"
                          />
                        ))}

                        {/* Canlı kırmızı şimdiki saat çizgisi */}
                        {isToday && nowTopPct !== null && (
                          <div
                            style={{ top: `${nowTopPct}%` }}
                            className="pointer-events-none absolute left-0 right-0 z-20 flex items-center"
                          >
                            <span className="-ml-1 h-2 w-2 rounded-full bg-rose-500" />
                            <div className="h-[1.5px] flex-1 bg-rose-500" />
                          </div>
                        )}

                        {/* Konumlandırılmış etkinlik blokları */}
                        {laidOut.map(({ event, topPct, heightPct, col, totalCols }) => {
                          const style = EVENT_COLORS[event.color] ?? EVENT_COLORS.sky;
                          const widthPct = 100 / totalCols;
                          const leftPct = col * widthPct;
                          return (
                            <div
                              key={event.id}
                              onClick={(e) => {
                                e.stopPropagation();
                                onEditEvent(event);
                              }}
                              style={{
                                top: `${topPct}%`,
                                height: `${heightPct}%`,
                                left: `calc(${leftPct}% + 2px)`,
                                width: `calc(${widthPct}% - 4px)`,
                              }}
                              className={`group absolute z-10 cursor-pointer overflow-hidden rounded-lg border px-2 py-1 text-left shadow-sm transition-all ${style.block} ${
                                event.done ? "opacity-50" : ""
                              }`}
                            >
                              <div className="flex items-start justify-between gap-1">
                                <p
                                  className={`truncate text-[11px] font-semibold leading-tight ${
                                    event.done ? "line-through" : ""
                                  }`}
                                >
                                  {event.title}
                                </p>
                                <div className="flex shrink-0 items-center gap-0.5">
                                  {event.notes && (
                                    <FileText className="h-2.5 w-2.5 opacity-75" />
                                  )}
                                  <Pencil className="h-2.5 w-2.5 opacity-0 transition-opacity group-hover:opacity-80" />
                                </div>
                              </div>
                              <p className="mt-0.5 truncate text-[10px] tabular-nums opacity-80">
                                {event.start_time}–
                                {event.end_time ??
                                  addOneHour(event.start_time ?? "09:00")}
                              </p>
                              {event.notes && (
                                <p className="mt-0.5 truncate text-[9px] opacity-75">
                                  {event.notes}
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </motion.div>
      </div>
    </AnimatePresence>
  );
}

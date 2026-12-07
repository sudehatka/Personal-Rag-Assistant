import type { EventColor, PlannerTask } from "@/lib/types";

export const WEEKDAYS_SHORT_TR = ["Pt", "Sa", "Ça", "Pe", "Cu", "Ct", "Pz"];
export const WEEKDAYS_TR = [
  "Pazartesi",
  "Salı",
  "Çarşamba",
  "Perşembe",
  "Cuma",
  "Cumartesi",
  "Pazar",
];
export const MONTHS_TR = [
  "Ocak",
  "Şubat",
  "Mart",
  "Nisan",
  "Mayıs",
  "Haziran",
  "Temmuz",
  "Ağustos",
  "Eylül",
  "Ekim",
  "Kasım",
  "Aralık",
];

export const START_HOUR = 7;
export const END_HOUR = 24; // 07:00 - 24:00 (17 saatlik aralık)
export const HOURS: number[] = Array.from(
  { length: END_HOUR - START_HOUR },
  (_, i) => START_HOUR + i
);

export interface ColorStyle {
  id: EventColor;
  label: string;
  dot: string;
  bar: string;
  block: string;
  chip: string;
  ring: string;
}

export const EVENT_COLORS: Record<EventColor, ColorStyle> = {
  indigo: {
    id: "indigo",
    label: "Ders / İş",
    dot: "bg-indigo-400",
    bar: "bg-indigo-400",
    block: "border-indigo-400/40 bg-indigo-500/20 text-indigo-100 hover:bg-indigo-500/30",
    chip: "bg-indigo-500/20 text-indigo-200 border-indigo-400/30",
    ring: "ring-indigo-400",
  },
  emerald: {
    id: "emerald",
    label: "Spor / Sağlık",
    dot: "bg-emerald-400",
    bar: "bg-emerald-400",
    block: "border-emerald-400/40 bg-emerald-500/20 text-emerald-100 hover:bg-emerald-500/30",
    chip: "bg-emerald-500/20 text-emerald-200 border-emerald-400/30",
    ring: "ring-emerald-400",
  },
  rose: {
    id: "rose",
    label: "Sınav / Önemli",
    dot: "bg-rose-400",
    bar: "bg-rose-400",
    block: "border-rose-400/40 bg-rose-500/20 text-rose-100 hover:bg-rose-500/30",
    chip: "bg-rose-500/20 text-rose-200 border-rose-400/30",
    ring: "ring-rose-400",
  },
  amber: {
    id: "amber",
    label: "Sosyal / Kişisel",
    dot: "bg-amber-400",
    bar: "bg-amber-400",
    block: "border-amber-400/40 bg-amber-500/20 text-amber-100 hover:bg-amber-500/30",
    chip: "bg-amber-500/20 text-amber-200 border-amber-400/30",
    ring: "ring-amber-400",
  },
  sky: {
    id: "sky",
    label: "Genel",
    dot: "bg-sky-400",
    bar: "bg-sky-400",
    block: "border-sky-400/40 bg-sky-500/20 text-sky-100 hover:bg-sky-500/30",
    chip: "bg-sky-500/20 text-sky-200 border-sky-400/30",
    ring: "ring-sky-400",
  },
  violet: {
    id: "violet",
    label: "Proje / Özel",
    dot: "bg-violet-400",
    bar: "bg-violet-400",
    block: "border-violet-400/40 bg-violet-500/20 text-violet-100 hover:bg-violet-500/30",
    chip: "bg-violet-500/20 text-violet-200 border-violet-400/30",
    ring: "ring-violet-400",
  },
};

export const EVENT_COLOR_LIST: ColorStyle[] = Object.values(EVENT_COLORS);

export function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function fromIsoDate(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

export function addDays(d: Date, delta: number): Date {
  const next = new Date(d.getFullYear(), d.getMonth(), d.getDate() + delta);
  return next;
}

/** Pazartesi = 0 ... Pazar = 6 */
export function mondayIndex(d: Date): number {
  return (d.getDay() + 6) % 7;
}

export function startOfWeekMonday(d: Date): Date {
  return addDays(d, -mondayIndex(d));
}

export function getMonthGridDays(year: number, monthIndex: number): Date[] {
  const first = new Date(year, monthIndex, 1);
  const start = startOfWeekMonday(first);
  return Array.from({ length: 42 }, (_, i) => addDays(start, i));
}

export function getWeekDays(anchor: Date): Date[] {
  const start = startOfWeekMonday(anchor);
  return Array.from({ length: 7 }, (_, i) => addDays(start, i));
}

export function hhmmToMinutes(hhmm: string | null | undefined): number {
  if (!hhmm) return 0;
  const [h, m] = hhmm.split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return 0;
  return h * 60 + m;
}

export function formatHour(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

export function addOneHour(hhmm: string): string {
  const mins = Math.min(hhmmToMinutes(hhmm) + 60, 23 * 60 + 59);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

export function formatLongDateTr(d: Date): string {
  return `${d.getDate()} ${MONTHS_TR[d.getMonth()]} ${WEEKDAYS_TR[mondayIndex(d)]}`;
}

export interface PositionedEvent {
  event: PlannerTask;
  topPct: number;
  heightPct: number;
  col: number;
  totalCols: number;
}

/** Çakışan saatli etkinlikleri Google Calendar gibi yan yana sütunlara yerleştirir. */
export function layoutTimedEvents(events: PlannerTask[]): PositionedEvent[] {
  const minStart = START_HOUR * 60;
  const maxEnd = END_HOUR * 60;
  const totalSpan = maxEnd - minStart;

  const timed = events
    .filter((e) => !e.all_day && e.start_time)
    .map((event) => {
      const rawStart = hhmmToMinutes(event.start_time);
      const rawEnd = event.end_time
        ? Math.max(hhmmToMinutes(event.end_time), rawStart + 30)
        : rawStart + 60;
      const clampedStart = Math.max(minStart, Math.min(rawStart, maxEnd - 30));
      const clampedEnd = Math.max(clampedStart + 30, Math.min(rawEnd, maxEnd));
      return { event, start: clampedStart, end: clampedEnd };
    })
    .sort((a, b) => a.start - b.start || b.end - a.end);

  if (timed.length === 0) return [];

  // Çakışan grupları (cluster) bul ve sütun ata
  const positioned: PositionedEvent[] = [];
  let cluster: typeof timed = [];
  let clusterEnd = -1;

  const flushCluster = () => {
    if (cluster.length === 0) return;
    const colEnds: number[] = [];
    const assigned: { item: (typeof timed)[number]; col: number }[] = [];

    for (const item of cluster) {
      let col = colEnds.findIndex((endMin) => endMin <= item.start);
      if (col === -1) {
        col = colEnds.length;
        colEnds.push(item.end);
      } else {
        colEnds[col] = item.end;
      }
      assigned.push({ item, col });
    }

    const totalCols = Math.max(colEnds.length, 1);
    for (const { item, col } of assigned) {
      positioned.push({
        event: item.event,
        topPct: ((item.start - minStart) / totalSpan) * 100,
        heightPct: Math.max(((item.end - item.start) / totalSpan) * 100, 3.2),
        col,
        totalCols,
      });
    }
    cluster = [];
    clusterEnd = -1;
  };

  for (const item of timed) {
    if (cluster.length === 0 || item.start < clusterEnd) {
      cluster.push(item);
      clusterEnd = Math.max(clusterEnd, item.end);
    } else {
      flushCluster();
      cluster.push(item);
      clusterEnd = item.end;
    }
  }
  flushCluster();

  return positioned;
}

"use client";

import { CalendarWidget } from "./CalendarWidget";
import { WeatherCard } from "./WeatherCard";

interface PlannerPanelProps {
  /** Sohbetten etkinlik/görev eklendiğinde artar; takvim yenilenir. */
  refreshKey: number;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 6) return "İyi geceler";
  if (hour < 12) return "Günaydın";
  if (hour < 18) return "İyi günler";
  return "İyi akşamlar";
}

function todayLabel(): string {
  return new Intl.DateTimeFormat("tr-TR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date());
}

export function PlannerPanel({ refreshKey, onNotify }: PlannerPanelProps) {
  return (
    <div className="flex h-full flex-col overflow-hidden px-3.5 py-4">
      {/* Minimalist karşılama */}
      <div className="mb-3">
        <p className="text-sm font-semibold tracking-tight text-zinc-100">
          {greeting()} 👋
        </p>
        <p className="text-[11px] capitalize text-zinc-500">{todayLabel()}</p>
      </div>

      {/* Minimalist Hava Durumu */}
      <WeatherCard onNotify={onNotify} />

      {/* Google Calendar Mantığında Yerel Takvim */}
      <CalendarWidget refreshKey={refreshKey} onNotify={onNotify} />
    </div>
  );
}

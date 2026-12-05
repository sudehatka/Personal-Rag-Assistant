"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Check,
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudRain,
  CloudSun,
  Droplets,
  MapPin,
  Plus,
  Snowflake,
  Sun,
  Trash2,
  Wind,
  type LucideIcon,
} from "lucide-react";
import {
  ApiError,
  createPlannerTask,
  deletePlannerTask,
  fetchPlannerTasks,
  fetchWeather,
  saveWeatherCity,
  setPlannerTaskDone,
} from "@/lib/api";
import type {
  PlannerTasksResponse,
  PlannerView,
  TaskScope,
  WeatherResponse,
} from "@/lib/types";

interface PlannerPanelProps {
  /** Sohbetten görev eklendiğinde/değiştiğinde artar; panel yenilenir. */
  refreshKey: number;
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const WEATHER_ICONS: Record<string, LucideIcon> = {
  sun: Sun,
  "cloud-sun": CloudSun,
  cloud: Cloud,
  fog: CloudFog,
  drizzle: CloudDrizzle,
  rain: CloudRain,
  snow: Snowflake,
  storm: CloudLightning,
};

const TABS: { id: PlannerView; label: string; scope: TaskScope; hint: string }[] =
  [
    { id: "today", label: "Günlük", scope: "day", hint: "Bugün için görev ekle…" },
    { id: "week", label: "Haftalık", scope: "week", hint: "Bu hafta için hedef ekle…" },
    { id: "month", label: "Aylık", scope: "month", hint: "Bu ay için hedef ekle…" },
  ];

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

function WeatherIcon({
  name,
  className,
}: {
  name: string;
  className?: string;
}) {
  const Icon = WEATHER_ICONS[name] ?? Cloud;
  return <Icon className={className} />;
}

export function PlannerPanel({ refreshKey, onNotify }: PlannerPanelProps) {
  const [view, setView] = useState<PlannerView>("today");
  const [data, setData] = useState<PlannerTasksResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState("");
  const [adding, setAdding] = useState(false);

  const [weather, setWeather] = useState<WeatherResponse | null>(null);
  const [weatherError, setWeatherError] = useState<string | null>(null);
  const [editingCity, setEditingCity] = useState(false);
  const [cityDraft, setCityDraft] = useState("");
  const cityInputRef = useRef<HTMLInputElement>(null);

  const loadTasks = useCallback(async () => {
    try {
      setData(await fetchPlannerTasks(view));
    } catch {
      // Backend kapalıyken mevcut listeyi koru
    } finally {
      setLoading(false);
    }
  }, [view]);

  useEffect(() => {
    setLoading(true);
    void loadTasks();
  }, [loadTasks, refreshKey]);

  const loadWeather = useCallback(async () => {
    try {
      setWeather(await fetchWeather());
      setWeatherError(null);
    } catch (err) {
      setWeatherError(
        err instanceof ApiError ? err.message : "Hava durumu alınamadı."
      );
    }
  }, []);

  useEffect(() => {
    void loadWeather();
    const timer = setInterval(() => void loadWeather(), 15 * 60 * 1000);
    return () => clearInterval(timer);
  }, [loadWeather]);

  useEffect(() => {
    if (editingCity) cityInputRef.current?.focus();
  }, [editingCity]);

  const activeTab = TABS.find((t) => t.id === view) ?? TABS[0];

  const handleAdd = async () => {
    const text = draft.trim();
    if (!text || adding) return;
    setAdding(true);
    try {
      const res = await createPlannerTask(text, activeTab.scope);
      setDraft("");
      onNotify({
        variant: res.created ? "success" : "warning",
        title: res.created ? "Listeye eklendi" : "Zaten listede",
        description: `${res.task.title} · ${res.message}`,
      });
      // Başka bir döneme eklendiyse o sekmeye geç
      const nextView: PlannerView =
        res.task.scope === "week"
          ? "week"
          : res.task.scope === "month"
            ? "month"
            : "today";
      if (nextView !== view) {
        setView(nextView);
      } else {
        await loadTasks();
      }
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Görev eklenemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
    } finally {
      setAdding(false);
    }
  };

  const handleToggle = async (id: string, done: boolean) => {
    setData((prev) =>
      prev
        ? {
            ...prev,
            pending_count: prev.pending_count + (done ? -1 : 1),
            groups: prev.groups.map((g) => ({
              ...g,
              tasks: g.tasks.map((t) => (t.id === id ? { ...t, done } : t)),
            })),
          }
        : prev
    );
    try {
      await setPlannerTaskDone(id, done);
    } catch {
      void loadTasks();
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deletePlannerTask(id);
    } finally {
      await loadTasks();
    }
  };

  const handleSaveCity = async () => {
    const city = cityDraft.trim();
    setEditingCity(false);
    if (!city || city.toLowerCase() === weather?.city.toLowerCase()) return;
    try {
      await saveWeatherCity(city);
      await loadWeather();
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Şehir değiştirilemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
    }
  };

  return (
    <div className="flex h-full flex-col overflow-y-auto px-4 py-5">
      {/* Karşılama */}
      <div className="mb-4">
        <p className="text-base font-semibold tracking-tight text-zinc-100">
          {greeting()} 👋
        </p>
        <p className="mt-0.5 text-xs capitalize text-zinc-500">{todayLabel()}</p>
      </div>

      {/* Hava Durumu */}
      <section className="rounded-2xl border border-white/10 bg-gradient-to-b from-white/[0.05] to-white/[0.015] p-4">
        {weather ? (
          <>
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                {editingCity ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handleSaveCity();
                    }}
                  >
                    <input
                      ref={cityInputRef}
                      value={cityDraft}
                      onChange={(e) => setCityDraft(e.target.value)}
                      onBlur={() => void handleSaveCity()}
                      placeholder="Şehir adı"
                      className="w-32 rounded-lg border border-white/15 bg-black/40 px-2 py-1 text-xs text-zinc-100 focus:border-white/30 focus:outline-none"
                    />
                  </form>
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      setCityDraft(weather.city);
                      setEditingCity(true);
                    }}
                    title="Şehri değiştir"
                    className="inline-flex items-center gap-1 text-xs font-medium text-zinc-300 transition-colors hover:text-white"
                  >
                    <MapPin className="h-3 w-3" />
                    {weather.city}
                  </button>
                )}
                <p className="mt-1 text-4xl font-semibold tracking-tight text-zinc-50">
                  {weather.temperature}°
                </p>
                <p className="text-xs text-zinc-400">{weather.label}</p>
              </div>
              <WeatherIcon
                name={weather.icon}
                className="h-12 w-12 shrink-0 text-amber-300/90"
              />
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-zinc-400">
              {weather.temp_max !== null && weather.temp_min !== null && (
                <span>
                  ↑ {weather.temp_max}° · ↓ {weather.temp_min}°
                </span>
              )}
              {weather.rain_chance !== null && (
                <span className="inline-flex items-center gap-1">
                  <Droplets className="h-3 w-3" />%{weather.rain_chance}
                </span>
              )}
              {weather.wind_kmh !== null && (
                <span className="inline-flex items-center gap-1">
                  <Wind className="h-3 w-3" />
                  {weather.wind_kmh} km/s
                </span>
              )}
            </div>

            {weather.days.length > 1 && (
              <div className="mt-3 grid grid-cols-4 gap-1 border-t border-white/[0.07] pt-3">
                {weather.days.slice(1, 5).map((day) => (
                  <div
                    key={day.date}
                    title={`${day.weekday}: ${day.label}`}
                    className="flex flex-col items-center gap-1 rounded-lg py-1 text-center"
                  >
                    <span className="text-[10px] text-zinc-500">
                      {day.weekday.slice(0, 3)}
                    </span>
                    <WeatherIcon
                      name={day.icon}
                      className="h-4 w-4 text-zinc-300"
                    />
                    <span className="text-[11px] text-zinc-300">
                      {day.temp_max}°
                      <span className="text-zinc-600"> {day.temp_min}°</span>
                    </span>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="flex items-center gap-3 py-2 text-xs text-zinc-500">
            <Cloud className="h-5 w-5 shrink-0 text-zinc-600" />
            <span>{weatherError ?? "Hava durumu yükleniyor…"}</span>
          </div>
        )}
      </section>

      {/* Yapılacaklar */}
      <section className="mt-5 flex min-h-0 flex-1 flex-col">
        <div className="mb-2.5 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-100">Yapılacaklar</h2>
          {data && data.pending_count > 0 && (
            <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] text-zinc-300">
              {data.pending_count} bekliyor
            </span>
          )}
        </div>

        <div className="grid grid-cols-3 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
          {TABS.map((tab) => {
            const active = tab.id === view;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setView(tab.id)}
                className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                  active ? "text-zinc-950" : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="planner-tab-pill"
                    transition={{ type: "spring", stiffness: 420, damping: 32 }}
                    className="absolute inset-0 rounded-lg bg-zinc-100"
                  />
                )}
                <span className="relative z-10">{tab.label}</span>
              </button>
            );
          })}
        </div>

        <form
          className="mt-3 flex items-center gap-2 rounded-xl border border-white/10 bg-zinc-900/60 px-3 py-1.5 focus-within:border-white/25"
          onSubmit={(e) => {
            e.preventDefault();
            void handleAdd();
          }}
        >
          <Plus className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={activeTab.hint}
            disabled={adding}
            className="min-w-0 flex-1 bg-transparent py-1 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
          />
        </form>
        <p className="mt-1.5 px-1 text-[10px] text-zinc-600">
          “yarın”, “cuma”, “12 aralık” yazarsan tarihi kendim ayarlarım.
        </p>

        <div className="mt-3 space-y-3.5 pb-2">
          {loading && !data ? (
            <div className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div
                  key={i}
                  className="h-9 animate-pulse rounded-xl bg-white/[0.03]"
                />
              ))}
            </div>
          ) : !data || data.total_count === 0 ? (
            <div className="rounded-xl border border-dashed border-white/10 px-4 py-6 text-center">
              <p className="text-xs font-medium text-zinc-400">
                {view === "today"
                  ? "Bugün için görev yok 🎉"
                  : view === "week"
                    ? "Bu hafta için görev yok"
                    : "Bu ay için görev yok"}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-zinc-600">
                Yukarıdan ekleyebilir ya da sohbete “yarın doktora gitmem
                lazım” yazabilirsin.
              </p>
            </div>
          ) : (
            <AnimatePresence initial={false}>
              {data.groups.map((group) => (
                <motion.div
                  key={group.key}
                  layout
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="space-y-1"
                >
                  <p
                    className={`px-1 text-[10px] font-semibold uppercase tracking-[0.12em] ${
                      group.key === "overdue"
                        ? "text-rose-400/90"
                        : "text-zinc-500"
                    }`}
                  >
                    {group.label}
                  </p>
                  {group.tasks.map((task) => (
                    <div
                      key={task.id}
                      className="group flex items-start gap-2.5 rounded-xl border border-white/[0.06] bg-white/[0.02] px-2.5 py-2 transition-colors hover:border-white/15"
                    >
                      <button
                        type="button"
                        onClick={() => void handleToggle(task.id, !task.done)}
                        aria-label={
                          task.done
                            ? "Tamamlanmadı olarak işaretle"
                            : "Tamamlandı olarak işaretle"
                        }
                        className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-md border transition-colors ${
                          task.done
                            ? "border-emerald-400 bg-emerald-400 text-zinc-950"
                            : "border-white/25 hover:border-white/50"
                        }`}
                      >
                        {task.done && <Check className="h-3 w-3" strokeWidth={3} />}
                      </button>
                      <span
                        className={`min-w-0 flex-1 break-words text-xs leading-snug ${
                          task.done
                            ? "text-zinc-600 line-through"
                            : "text-zinc-200"
                        }`}
                      >
                        {task.title}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleDelete(task.id)}
                        aria-label="Görevi sil"
                        className="shrink-0 rounded-md p-1 text-zinc-600 opacity-0 transition-all hover:bg-white/[0.06] hover:text-rose-300 focus:opacity-100 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  ))}
                </motion.div>
              ))}
            </AnimatePresence>
          )}
        </div>
      </section>
    </div>
  );
}

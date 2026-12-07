"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ChevronDown,
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudMoon,
  CloudRain,
  CloudSun,
  Droplets,
  MapPin,
  Moon,
  RefreshCw,
  Snowflake,
  Sun,
  Sunrise,
  Sunset,
  Wind,
  type LucideIcon,
} from "lucide-react";
import {
  ApiError,
  fetchWeather,
  saveWeatherCity,
  searchWeatherCities,
} from "@/lib/api";
import type { WeatherCityCandidate, WeatherResponse } from "@/lib/types";

interface WeatherCardProps {
  onNotify: (toast: {
    variant: "success" | "warning" | "error" | "info";
    title: string;
    description?: string;
  }) => void;
}

const WEATHER_ICONS: Record<string, LucideIcon> = {
  sun: Sun,
  moon: Moon,
  "cloud-sun": CloudSun,
  "cloud-moon": CloudMoon,
  cloud: Cloud,
  fog: CloudFog,
  drizzle: CloudDrizzle,
  rain: CloudRain,
  snow: Snowflake,
  storm: CloudLightning,
};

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

function iconTint(name: string): string {
  switch (name) {
    case "sun":
      return "text-amber-300";
    case "moon":
    case "cloud-moon":
      return "text-indigo-300";
    case "cloud-sun":
      return "text-amber-200";
    case "rain":
    case "drizzle":
      return "text-sky-300";
    case "snow":
      return "text-cyan-200";
    case "storm":
      return "text-violet-300";
    default:
      return "text-zinc-300";
  }
}

export function WeatherCard({ onNotify }: WeatherCardProps) {
  const [weather, setWeather] = useState<WeatherResponse | null>(null);
  const [weatherError, setWeatherError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [showDetails, setShowDetails] = useState(false);

  const [editingCity, setEditingCity] = useState(false);
  const [cityDraft, setCityDraft] = useState("");
  const [candidates, setCandidates] = useState<WeatherCityCandidate[]>([]);
  const cityInputRef = useRef<HTMLInputElement>(null);

  const loadWeather = useCallback(async (force: boolean = false) => {
    if (force) setRefreshing(true);
    try {
      const next = await fetchWeather(force);
      setWeather(next);
      setWeatherError(null);
    } catch (err) {
      setWeatherError(
        err instanceof ApiError ? err.message : "Hava durumu alınamadı."
      );
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadWeather(false);
    const timer = setInterval(() => void loadWeather(false), 10 * 60 * 1000);
    return () => clearInterval(timer);
  }, [loadWeather]);

  useEffect(() => {
    if (editingCity) cityInputRef.current?.focus();
  }, [editingCity]);

  useEffect(() => {
    if (!editingCity) {
      setCandidates([]);
      return;
    }
    const q = cityDraft.trim();
    if (q.length < 2) {
      setCandidates([]);
      return;
    }
    const timer = setTimeout(() => {
      void searchWeatherCities(q)
        .then(setCandidates)
        .catch(() => setCandidates([]));
    }, 220);
    return () => clearTimeout(timer);
  }, [cityDraft, editingCity]);

  const handleSelectCity = async (
    city: string,
    coords?: { latitude: number; longitude: number }
  ) => {
    const cleaned = city.trim();
    setEditingCity(false);
    setCandidates([]);
    if (!cleaned) return;
    setRefreshing(true);
    try {
      await saveWeatherCity(cleaned, coords);
      await loadWeather(true);
      onNotify({
        variant: "success",
        title: "Konum güncellendi",
        description: `${cleaned} hava durumu yüklendi.`,
      });
    } catch (err) {
      onNotify({
        variant: "error",
        title: "Şehir değiştirilemedi",
        description:
          err instanceof ApiError ? err.message : "Sunucuya ulaşılamadı.",
      });
      setRefreshing(false);
    }
  };

  return (
    <section className="rounded-2xl border border-white/10 bg-gradient-to-b from-white/[0.045] to-white/[0.015] px-3.5 py-2.5">
      {weather ? (
        <>
          {/* Minimalist üst satır: Konum + Saat + Yenile + Detay aç/kapa */}
          <div className="flex items-center justify-between gap-2">
            <div className="relative min-w-0 flex-1">
              {editingCity ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void handleSelectCity(cityDraft);
                  }}
                >
                  <input
                    ref={cityInputRef}
                    value={cityDraft}
                    onChange={(e) => setCityDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        setEditingCity(false);
                        setCandidates([]);
                      }
                    }}
                    placeholder="Şehir ara…"
                    className="w-full rounded-lg border border-white/20 bg-black/50 px-2 py-0.5 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-white/35 focus:outline-none"
                  />
                  {candidates.length > 0 && (
                    <div className="absolute left-0 right-0 top-full z-30 mt-1 overflow-hidden rounded-xl border border-white/15 bg-zinc-950/95 shadow-2xl backdrop-blur">
                      {candidates.map((c) => (
                        <button
                          key={`${c.name}-${c.latitude}-${c.longitude}`}
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            void handleSelectCity(c.name, {
                              latitude: c.latitude,
                              longitude: c.longitude,
                            });
                          }}
                          className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-xs text-zinc-200 transition-colors hover:bg-white/10"
                        >
                          <span className="truncate font-medium">{c.name}</span>
                          <span className="shrink-0 text-[10px] text-zinc-500">
                            {[c.admin1, c.country].filter(Boolean).join(", ")}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setCityDraft(weather.city);
                    setEditingCity(true);
                  }}
                  title="Konumu değiştir"
                  className="inline-flex max-w-full items-center gap-1 text-[11px] font-medium text-zinc-300 transition-colors hover:text-white"
                >
                  <MapPin className="h-3 w-3 shrink-0 text-sky-400" />
                  <span className="truncate">{weather.city}</span>
                </button>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-1">
              {weather.observed_at && (
                <span className="text-[10px] tabular-nums text-zinc-500">
                  {weather.observed_at}
                </span>
              )}
              <button
                type="button"
                onClick={() => void loadWeather(true)}
                disabled={refreshing}
                title="Yenile"
                aria-label="Hava durumunu yenile"
                className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3 w-3 ${refreshing ? "animate-spin" : ""}`}
                />
              </button>
              <button
                type="button"
                onClick={() => setShowDetails((prev) => !prev)}
                title={showDetails ? "Detayı gizle" : "7 günlük ve saatlik detayı göster"}
                aria-label="Hava durumu detayını aç veya kapat"
                className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[10px] text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
              >
                <span>Detay</span>
                <ChevronDown
                  className={`h-3 w-3 transition-transform ${showDetails ? "rotate-180" : ""}`}
                />
              </button>
            </div>
          </div>

          {/* Kompakt ana özet */}
          <div className="mt-1.5 flex items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="flex items-baseline gap-2">
                <span className="text-2xl font-semibold tabular-nums tracking-tight text-zinc-50">
                  {weather.temperature}°
                </span>
                <span className="truncate text-xs text-zinc-300">
                  {weather.label}
                </span>
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[10px] tabular-nums text-zinc-500">
                {weather.feels_like !== null && (
                  <span>Hissedilen {weather.feels_like}°</span>
                )}
                {weather.temp_max !== null && weather.temp_min !== null && (
                  <span>
                    ↑{weather.temp_max}° ↓{weather.temp_min}°
                  </span>
                )}
                {weather.rain_chance !== null && (
                  <span className="inline-flex items-center gap-0.5 text-sky-300/90">
                    <Droplets className="h-2.5 w-2.5" />%{weather.rain_chance}
                  </span>
                )}
                {weather.wind_kmh !== null && (
                  <span className="inline-flex items-center gap-0.5">
                    <Wind className="h-2.5 w-2.5" />
                    {weather.wind_kmh} km/s
                    {weather.wind_direction_label
                      ? ` ${weather.wind_direction_label}`
                      : ""}
                  </span>
                )}
              </div>
            </div>

            <WeatherIcon
              name={weather.icon}
              className={`h-8 w-8 shrink-0 ${iconTint(weather.icon)}`}
            />
          </div>

          {/* İsteğe bağlı açılır detay (varsayılan kapalı — sağ paneli ferah tutar) */}
          <AnimatePresence initial={false}>
            {showDetails && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: "auto", opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.18 }}
                className="overflow-hidden"
              >
                {/* Nem, UV, Gün Doğumu/Batımı */}
                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.07] pt-2 text-[10px] tabular-nums text-zinc-400">
                  <span>Nem %{weather.humidity ?? "—"}</span>
                  <span>UV {weather.uv_index_max ?? "—"}</span>
                  <span className="inline-flex items-center gap-1">
                    <Sunrise className="h-3 w-3 text-amber-300/80" />
                    {weather.sunrise ?? "—"}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Sunset className="h-3 w-3 text-orange-300/80" />
                    {weather.sunset ?? "—"}
                  </span>
                </div>

                {/* Kompakt 7 günlük tek satır özet */}
                {weather.days.length > 0 && (
                  <div className="mt-2 grid grid-cols-7 gap-0.5 border-t border-white/[0.07] pt-2">
                    {weather.days.map((day, idx) => (
                      <div
                        key={day.date}
                        title={`${day.weekday} (${day.short_date}): ${day.label}, ${day.temp_min}°/${day.temp_max}°${day.rain_chance ? `, yağış %${day.rain_chance}` : ""}`}
                        className={`flex flex-col items-center gap-0.5 rounded-lg py-1 text-center ${
                          idx === 0 ? "bg-white/[0.05]" : ""
                        }`}
                      >
                        <span className="text-[9px] text-zinc-500">
                          {idx === 0 ? "Bug" : day.weekday.slice(0, 3)}
                        </span>
                        <WeatherIcon
                          name={day.icon}
                          className={`h-3.5 w-3.5 ${iconTint(day.icon)}`}
                        />
                        <span className="text-[10px] font-medium tabular-nums text-zinc-200">
                          {day.temp_max}°
                        </span>
                        <span className="text-[9px] tabular-nums text-zinc-600">
                          {day.temp_min}°
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <p className="mt-2 text-[10px] text-zinc-500">
                  Sohbete “bir haftalık hava durumu çıkar” veya “saatlik hava
                  durumu” yazarak tam döküm alabilirsin.
                </p>
              </motion.div>
            )}
          </AnimatePresence>
        </>
      ) : (
        <div className="flex items-center justify-between gap-2 py-1 text-xs text-zinc-500">
          <div className="flex items-center gap-2">
            <Cloud className="h-4 w-4 shrink-0 text-zinc-600" />
            <span>{weatherError ?? "Hava durumu yükleniyor…"}</span>
          </div>
          {weatherError && (
            <button
              type="button"
              onClick={() => void loadWeather(true)}
              className="rounded-md border border-white/10 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-white/[0.06]"
            >
              Tekrar
            </button>
          )}
        </div>
      )}
    </section>
  );
}

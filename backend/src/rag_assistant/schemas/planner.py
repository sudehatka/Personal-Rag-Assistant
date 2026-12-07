"""Planlayici (yapilacaklar + hava durumu) semalari."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TaskScope = Literal["day", "week", "month"]
EventColor = Literal["indigo", "emerald", "amber", "rose", "sky", "violet"]


class PlannerTask(BaseModel):
    id: str
    title: str
    scope: TaskScope = "day"
    date: str = Field(description="Gunluk: tarih, haftalik: pazartesi, aylik: ayin ilk gunu")
    start_time: str | None = Field(default=None, description="HH:MM baslangic saati")
    end_time: str | None = Field(default=None, description="HH:MM bitis saati")
    all_day: bool = True
    color: EventColor = "indigo"
    notes: str = ""
    done: bool = False
    created_at: str = ""


class CalendarRangeResponse(BaseModel):
    start: str
    end: str
    events: list[PlannerTask] = Field(default_factory=list)


class PlannerGroup(BaseModel):
    key: str
    label: str
    tasks: list[PlannerTask] = Field(default_factory=list)


class PlannerTasksResponse(BaseModel):
    view: str
    label: str
    groups: list[PlannerGroup] = Field(default_factory=list)
    pending_count: int = 0
    total_count: int = 0


class PlannerTaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    scope: TaskScope | None = None
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    all_day: bool | None = None
    color: EventColor | None = None
    notes: str = Field(default="", max_length=2000)
    parse: bool = Field(default=True)


class PlannerTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    done: bool | None = None
    scope: TaskScope | None = None
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    all_day: bool | None = None
    color: EventColor | None = None
    notes: str | None = Field(default=None, max_length=2000)


class PlannerTaskCreateResponse(BaseModel):
    task: PlannerTask
    created: bool
    message: str


class PlannerSettings(BaseModel):
    city: str = Field(default="İstanbul", min_length=1, max_length=80)
    latitude: float | None = None
    longitude: float | None = None


class WeatherCityCandidate(BaseModel):
    name: str
    admin1: str | None = None
    country: str | None = None
    latitude: float
    longitude: float


class WeatherHour(BaseModel):
    time: str
    hour_label: str
    temperature: int
    label: str
    icon: str
    precipitation_mm: float = 0.0
    is_day: bool = True


class WeatherDay(BaseModel):
    date: str
    weekday: str
    short_date: str = ""
    label: str
    icon: str
    temp_max: int
    temp_min: int
    rain_chance: int | None = None
    precipitation_sum_mm: float | None = None
    sunrise: str | None = None
    sunset: str | None = None
    uv_index_max: float | None = None
    wind_max_kmh: int | None = None


class WeatherResponse(BaseModel):
    city: str
    country: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    timezone: str | None = None
    temperature: int
    feels_like: int | None = None
    label: str
    icon: str
    is_day: bool = True
    humidity: int | None = None
    wind_kmh: int | None = None
    wind_direction_deg: int | None = None
    wind_direction_label: str | None = None
    precipitation_mm: float | None = None
    temp_max: int | None = None
    temp_min: int | None = None
    rain_chance: int | None = None
    sunrise: str | None = None
    sunset: str | None = None
    uv_index_max: float | None = None
    hourly: list[WeatherHour] = Field(default_factory=list)
    days: list[WeatherDay] = Field(default_factory=list)
    observed_at: str = ""
    updated_at: str = ""

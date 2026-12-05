"""Planlayıcı API modelleri."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TaskScope = Literal["day", "week", "month"]


class PlannerTask(BaseModel):
    id: str
    title: str
    scope: TaskScope
    date: str = Field(description="Günlük: tarih, haftalık: haftanın pazartesisi, aylık: ayın ilk günü")
    done: bool = False
    created_at: str = ""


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
    parse: bool = Field(
        default=True,
        description="Metindeki 'yarın', 'cuma', '12 aralık' gibi tarih ifadelerini otomatik algıla",
    )


class PlannerTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    done: bool | None = None
    scope: TaskScope | None = None
    date: str | None = None


class PlannerTaskCreateResponse(BaseModel):
    task: PlannerTask
    created: bool
    message: str


class PlannerSettings(BaseModel):
    city: str = Field(default="İstanbul", min_length=1, max_length=80)


class WeatherDay(BaseModel):
    date: str
    weekday: str
    label: str
    icon: str
    temp_max: int
    temp_min: int
    rain_chance: int | None = None


class WeatherResponse(BaseModel):
    city: str
    country: str | None = None
    temperature: int
    feels_like: int | None = None
    label: str
    icon: str
    humidity: int | None = None
    wind_kmh: int | None = None
    temp_max: int | None = None
    temp_min: int | None = None
    rain_chance: int | None = None
    days: list[WeatherDay] = Field(default_factory=list)
    updated_at: str = ""

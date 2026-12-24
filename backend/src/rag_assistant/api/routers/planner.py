"""Planlayıcı (yapılacaklar + hava durumu) REST router'ı."""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.planner.commands import parse_add_with_time
from rag_assistant.planner.dates import describe_target
from rag_assistant.planner.store import get_store
from rag_assistant.planner.views import build_view, list_calendar_range
from rag_assistant.planner.weather import (
    get_weather,
    load_planner_settings,
    save_planner_settings,
    search_cities,
)
from rag_assistant.schemas.planner import (
    CalendarRangeResponse,
    PlannerSettings,
    PlannerTask,
    PlannerTaskCreate,
    PlannerTaskCreateResponse,
    PlannerTasksResponse,
    PlannerTaskUpdate,
    WeatherCityCandidate,
    WeatherResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/planner", tags=["Planner"])

_VIEWS = {"today", "tomorrow", "week", "nextweek", "month", "nextmonth", "date", "all"}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _validate_hhmm(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not _HHMM_RE.match(value):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Geçersiz saat biçimi (SS:DD olmalı, örn. 14:30).",
        )
    return value


def _parse_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Geçersiz tarih biçimi (YYYY-AA-GG olmalı).",
        ) from exc


@router.get("/tasks", response_model=PlannerTasksResponse)
async def list_tasks(
    view: str = Query(default="today"),
    on: str | None = Query(default=None, alias="date"),
) -> PlannerTasksResponse:
    if view not in _VIEWS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geçersiz görünüm.")
    return await run_in_threadpool(build_view, view, date.today(), _parse_iso(on))


@router.get("/calendar", response_model=CalendarRangeResponse)
async def calendar_range(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> CalendarRangeResponse:
    today = date.today()
    start_day = _parse_iso(start) or today.replace(day=1)
    end_day = _parse_iso(end) or (start_day + timedelta(days=41))
    if end_day < start_day:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Bitiş tarihi başlangıç tarihinden önce olamaz.",
        )
    return await run_in_threadpool(list_calendar_range, start_day, end_day)


@router.post("/tasks", response_model=PlannerTaskCreateResponse)
async def create_task(payload: PlannerTaskCreate) -> PlannerTaskCreateResponse:
    today = date.today()
    default_scope = payload.scope or "day"
    default_day = _parse_iso(payload.date) or today
    explicit_start = _validate_hhmm(payload.start_time)
    explicit_end = _validate_hhmm(payload.end_time)

    if payload.parse:
        title, scope, day, found, parsed_start, parsed_end = parse_add_with_time(
            payload.title, today, default_scope, default_day
        )
        if not found:
            scope, day = default_scope, default_day
        start_time = explicit_start or parsed_start
        end_time = explicit_end or (parsed_end if not explicit_start else None)
    else:
        title, scope, day = payload.title.strip(), default_scope, default_day
        start_time, end_time = explicit_start, explicit_end

    if not title:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Etkinlik başlığı boş olamaz.")

    all_day = payload.all_day if payload.all_day is not None else (start_time is None)
    task, created = await run_in_threadpool(
        get_store().add,
        title,
        scope,
        day,
        start_time=start_time,
        end_time=end_time,
        all_day=all_day,
        color=payload.color,
        notes=payload.notes,
    )
    when_text = describe_target(scope, day, today)
    return PlannerTaskCreateResponse(
        task=PlannerTask(**task),
        created=created,
        message=f"{when_text} için eklendi." if created else "Bu etkinlik zaten takvimde.",
    )


@router.patch("/tasks/{task_id}", response_model=PlannerTask)
async def update_task(task_id: str, payload: PlannerTaskUpdate) -> PlannerTask:
    _parse_iso(payload.date)
    start_time = _validate_hhmm(payload.start_time) if payload.start_time is not None else None
    end_time = _validate_hhmm(payload.end_time) if payload.end_time is not None else None
    update_kwargs: dict = {
        "title": payload.title,
        "done": payload.done,
        "scope": payload.scope,
        "date": payload.date,
        "all_day": payload.all_day,
        "color": payload.color,
        "notes": payload.notes,
    }
    if payload.start_time is not None:
        update_kwargs["start_time"] = start_time
    if payload.end_time is not None:
        update_kwargs["end_time"] = end_time

    updated = await run_in_threadpool(get_store().update, task_id, **update_kwargs)
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Etkinlik bulunamadı.")
    return PlannerTask(**updated)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: str) -> None:
    if not await run_in_threadpool(get_store().delete, task_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Görev bulunamadı.")


@router.get("/settings", response_model=PlannerSettings)
async def read_settings() -> PlannerSettings:
    return await run_in_threadpool(load_planner_settings)


@router.put("/settings", response_model=PlannerSettings)
async def write_settings(payload: PlannerSettings) -> PlannerSettings:
    if payload.latitude is None or payload.longitude is None:
        try:
            resolved = await run_in_threadpool(get_weather, payload.city, force=True)
            payload = PlannerSettings(
                city=resolved.city,
                latitude=resolved.latitude,
                longitude=resolved.longitude,
            )
        except ValueError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                "Şehir doğrulanamadı; internet bağlantını kontrol et.",
            ) from exc
    return await run_in_threadpool(save_planner_settings, payload)


@router.get("/weather/search", response_model=list[WeatherCityCandidate])
async def weather_search(
    q: str = Query(..., min_length=2, max_length=80),
) -> list[WeatherCityCandidate]:
    try:
        return await run_in_threadpool(search_cities, q, 6)
    except Exception as exc:
        logger.warning("Şehir araması başarısız: %s", type(exc).__name__)
        return []


@router.get("/weather", response_model=WeatherResponse)
async def weather(
    city: str | None = Query(default=None),
    force: bool = Query(default=False),
) -> WeatherResponse:
    try:
        return await run_in_threadpool(get_weather, city, force=force)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except Exception as exc:
        logger.warning("Hava durumu alınamadı: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Hava durumu şu an alınamıyor. İnternet bağlantını kontrol et.",
        ) from exc

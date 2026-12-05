"""Planlayici (yapilacaklar + hava durumu) REST router'i."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.planner.tasks import build_view, describe_target, get_store, parse_add
from rag_assistant.planner.weather import get_weather, load_planner_settings, save_planner_settings
from rag_assistant.schemas.planner import (
    PlannerSettings,
    PlannerTask,
    PlannerTaskCreate,
    PlannerTaskCreateResponse,
    PlannerTasksResponse,
    PlannerTaskUpdate,
    WeatherResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/planner", tags=["Planner"])

_VIEWS = {"today", "tomorrow", "week", "nextweek", "month", "nextmonth", "date", "all"}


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


@router.post("/tasks", response_model=PlannerTaskCreateResponse)
async def create_task(payload: PlannerTaskCreate) -> PlannerTaskCreateResponse:
    today = date.today()
    default_scope = payload.scope or "day"
    default_day = _parse_iso(payload.date) or today

    if payload.parse:
        title, scope, day, found = parse_add(payload.title, today, default_scope, default_day)
        if not found:
            scope, day = default_scope, default_day
    else:
        title, scope, day = payload.title.strip(), default_scope, default_day

    if not title:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Görev başlığı boş olamaz.")

    task, created = await run_in_threadpool(get_store().add, title, scope, day)
    when_text = describe_target(scope, day, today)
    return PlannerTaskCreateResponse(
        task=PlannerTask(**task),
        created=created,
        message=f"{when_text} için eklendi." if created else "Bu görev zaten listede.",
    )


@router.patch("/tasks/{task_id}", response_model=PlannerTask)
async def update_task(task_id: str, payload: PlannerTaskUpdate) -> PlannerTask:
    _parse_iso(payload.date)
    updated = await run_in_threadpool(
        get_store().update,
        task_id,
        title=payload.title,
        done=payload.done,
        scope=payload.scope,
        date=payload.date,
    )
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Görev bulunamadı.")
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
    try:
        await run_in_threadpool(get_weather, payload.city)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Şehir doğrulanamadı; internet bağlantını kontrol et.",
        ) from exc
    return await run_in_threadpool(save_planner_settings, payload)


@router.get("/weather", response_model=WeatherResponse)
async def weather(city: str | None = Query(default=None)) -> WeatherResponse:
    try:
        return await run_in_threadpool(get_weather, city)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except Exception as exc:
        logger.warning("Hava durumu alinamadi: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Hava durumu şu an alınamıyor. İnternet bağlantını kontrol et.",
        ) from exc

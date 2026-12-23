"""Cevaplara verilen insan geri bildirimi (/api/feedback) router'i."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from rag_assistant.core.feedback import save_feedback, summarize_feedback
from rag_assistant.schemas import FeedbackRequest, FeedbackSummary

router = APIRouter(tags=["Feedback"])


@router.post("/feedback", response_model=FeedbackSummary, summary="Cevabi begen / begenme")
async def create_feedback(request: FeedbackRequest) -> FeedbackSummary:
    return await run_in_threadpool(save_feedback, request)


@router.get("/feedback", response_model=FeedbackSummary, summary="Geri bildirim ozeti")
async def get_feedback() -> FeedbackSummary:
    return await run_in_threadpool(summarize_feedback)

"""Kullanıcı geri bildirimlerini (beğen / beğenme) yerel bir JSONL dosyasında biriktirir."""

from __future__ import annotations

import json
import threading
from collections import Counter
from datetime import UTC, datetime

from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import FeedbackRequest, FeedbackSummary

_LOCK = threading.Lock()


def save_feedback(feedback: FeedbackRequest, app_settings: Settings = settings) -> FeedbackSummary:
    record = {"time": datetime.now(UTC).isoformat(), **feedback.model_dump()}
    path = app_settings.feedback_path
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return summarize_feedback(app_settings)


def summarize_feedback(app_settings: Settings = settings) -> FeedbackSummary:
    path = app_settings.feedback_path
    if not path.exists():
        return FeedbackSummary()
    counts: Counter[str] = Counter()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                counts[json.loads(line)["rating"]] += 1
            except (ValueError, KeyError, TypeError):
                continue
    return FeedbackSummary(up=counts["up"], down=counts["down"])

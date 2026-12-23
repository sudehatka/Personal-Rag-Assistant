"""Beğen / beğenme geri bildirimi testleri."""

from __future__ import annotations

from rag_assistant.core.feedback import save_feedback, summarize_feedback
from rag_assistant.core.settings import Settings
from rag_assistant.schemas import FeedbackRequest


def test_feedback_is_appended_and_counted(temp_settings: Settings) -> None:
    assert summarize_feedback(temp_settings).up == 0
    save_feedback(FeedbackRequest(rating="up", question="soru", answer="cevap"), temp_settings)
    summary = save_feedback(FeedbackRequest(rating="down"), temp_settings)

    assert (summary.up, summary.down) == (1, 1)
    assert len(temp_settings.feedback_path.read_text(encoding="utf-8").splitlines()) == 2

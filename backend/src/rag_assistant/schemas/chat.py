"""Sohbet sorgusu, akis yaniti ve kalici sohbet gecmisi semalari."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from rag_assistant.schemas.documents import SourceMetadata


class ChatHistoryItem(BaseModel):
    """Onceki sohbet mesaji (cok turlu dogal sohbet baglami icin)."""

    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class ChatRequest(BaseModel):
    """RAG sohbet sorgusu istegi."""

    query: str = Field(..., min_length=1, description="Kullanicinin dogal dil sorusu")
    source_type: str | None = Field(default=None, description="Opsiyonel kaynak turu filtresi")
    category: str | None = Field(default=None, description="Opsiyonel kategori filtresi")
    model: str | None = Field(
        default=None,
        description="Opsiyonel yerel Ollama model adi (orn: qwen2.5:3b veya qwen2.5:7b)",
    )
    history: list[ChatHistoryItem] = Field(
        default_factory=list,
        description="Son sohbet gecmisi (en fazla 10 mesaj)",
    )


class ChatResponse(BaseModel):
    """Kaynakcali RAG sohbet yaniti."""

    answer: str = Field(..., description="LLM tarafindan uretilen Turkce yanit")
    sources: list[SourceMetadata] = Field(default_factory=list)
    retrieved_chunks: int = Field(default=0)
    filters_applied: dict[str, str] = Field(default_factory=dict)
    planner_updated: bool = Field(default=False)
    kind: str = Field(default="rag", description="Yanit turu: rag, planner veya weather")


class StoredChatMessage(BaseModel):
    """Diskte saklanan tekil sohbet mesaji."""

    id: str
    role: Literal["user", "assistant"]
    content: str
    sources: list[SourceMetadata] | None = None
    retrievedChunks: int | None = None
    filtersApplied: dict[str, str] | None = None
    createdAt: str
    isError: bool | None = None
    feedback: Literal["up", "down"] | None = None


class StoredChatSession(BaseModel):
    """Diskte saklanan sohbet oturumu."""

    id: str
    title: str
    category: str | None = None
    messages: list[StoredChatMessage] = Field(default_factory=list)
    updatedAt: str


class FeedbackRequest(BaseModel):
    """Bir cevaba verilen begen / begenme geri bildirimi (insan degerlendirmesi)."""

    rating: Literal["up", "down"]
    question: str = Field(default="", max_length=4000)
    answer: str = Field(default="", max_length=20000)
    sources: list[str] = Field(default_factory=list, max_length=20)


class FeedbackSummary(BaseModel):
    """Toplanan geri bildirimlerin ozeti."""

    status: str = "ok"
    up: int = 0
    down: int = 0


class ChatRenameRequest(BaseModel):
    """Sohbet basligi yeniden adlandirma istegi."""

    title: str = Field(..., min_length=1, max_length=80)

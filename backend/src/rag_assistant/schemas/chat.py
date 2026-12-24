"""Sohbet sorgusu, akış yanıtı ve kalıcı sohbet geçmişi şemaları."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from rag_assistant.schemas.documents import SourceMetadata


class ChatHistoryItem(BaseModel):
    """Önceki sohbet mesajı (çok turlu doğal sohbet bağlamı için)."""

    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class ChatRequest(BaseModel):
    """RAG sohbet sorgusu isteği."""

    query: str = Field(..., min_length=1, description="Kullanıcının doğal dil sorusu")
    source_type: str | None = Field(default=None, description="Opsiyonel kaynak türü filtresi")
    category: str | None = Field(default=None, description="Opsiyonel kategori filtresi")
    model: str | None = Field(
        default=None,
        description="Opsiyonel yerel Ollama model adı (örn: qwen2.5:3b veya qwen2.5:7b)",
    )
    history: list[ChatHistoryItem] = Field(
        default_factory=list,
        description="Son sohbet geçmişi (en fazla 10 mesaj)",
    )


class ChatResponse(BaseModel):
    """Kaynakçalı RAG sohbet yanıtı."""

    answer: str = Field(..., description="LLM tarafından üretilen Türkçe yanıt")
    sources: list[SourceMetadata] = Field(default_factory=list)
    retrieved_chunks: int = Field(default=0)
    filters_applied: dict[str, str] = Field(default_factory=dict)
    planner_updated: bool = Field(default=False)
    kind: str = Field(default="rag", description="Yanıt türü: rag, planner veya weather")


class StoredChatMessage(BaseModel):
    """Diskte saklanan tekil sohbet mesajı."""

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
    """Bir cevaba verilen beğen / beğenme geri bildirimi (insan değerlendirmesi)."""

    rating: Literal["up", "down"]
    question: str = Field(default="", max_length=4000)
    answer: str = Field(default="", max_length=20000)
    sources: list[str] = Field(default_factory=list, max_length=20)


class FeedbackSummary(BaseModel):
    """Toplanan geri bildirimlerin özeti."""

    status: str = "ok"
    up: int = 0
    down: int = 0


class ChatRenameRequest(BaseModel):
    """Sohbet başlığı yeniden adlandırma isteği."""

    title: str = Field(..., min_length=1, max_length=80)

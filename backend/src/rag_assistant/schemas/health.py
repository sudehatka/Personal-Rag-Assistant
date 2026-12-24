"""Sistem ve Ollama sağlık kontrolü şemaları."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class OllamaHealthStatus(BaseModel):
    connected: bool
    base_url: str
    available_models: list[str] = Field(default_factory=list)
    llm_model: str
    llm_model_ready: bool
    embedding_model: str
    embedding_model_ready: bool
    error: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app: str
    version: str
    ollama: OllamaHealthStatus
    vector_store_ready: bool
    indexed_chunks: int
    search_ready: bool = Field(default=False, description="Arama hattı ısındı mı")

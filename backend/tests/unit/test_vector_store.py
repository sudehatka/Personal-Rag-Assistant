"""Vektör deposu: aynı anda gelen ilk erişimler."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from rag_assistant.core.settings import Settings
from rag_assistant.rag import vector_store


def test_store_is_created_once_when_threads_start_together(
    temp_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[object] = []

    def slow_client(**_: Any) -> object:
        time.sleep(0.05)
        created.append(object())
        return created[-1]

    monkeypatch.setattr(vector_store, "Chroma", slow_client)
    manager = vector_store.VectorStoreManager(temp_settings)
    with ThreadPoolExecutor(4) as pool:
        stores = list(pool.map(lambda _: manager.store, range(4)))

    assert len(created) == 1
    assert all(store is stores[0] for store in stores)

"""Soru cevaplanırken arka plan indekslemesini bekletir; ekran kartı tek işe odaklanır."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

_condition = threading.Condition()
_active_questions = 0

# Arama hattı (anahtar kelime indeksi + reranker) belleğe alındığında işaretlenir
search_ready = threading.Event()


@contextmanager
def answering() -> Iterator[None]:
    """Bir soru cevaplanırken etkin olan bağlam."""
    global _active_questions
    with _condition:
        _active_questions += 1
    try:
        yield
    finally:
        with _condition:
            _active_questions -= 1
            _condition.notify_all()


def wait_until_idle(max_seconds: float = 120.0) -> None:
    """Cevaplanan soru varsa bitmesini bekler; takılan bir soru işi sonsuza dek durdurmaz."""
    deadline = time.monotonic() + max_seconds
    with _condition:
        while _active_questions > 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            _condition.wait(remaining)

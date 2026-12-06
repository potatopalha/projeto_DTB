"""Progresso por contexto de execução e adaptação de logs para a interface."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import queue
from typing import Callable, Iterator


ProgressCallback = Callable[[int, str], None]
_callback: ContextVar[ProgressCallback | None] = ContextVar("dtb_progress_callback", default=None)


@contextmanager
def progress_session(callback: ProgressCallback) -> Iterator[None]:
    """Associa o callback ao contexto e restaura o anterior mesmo em falhas."""
    token = _callback.set(callback)
    try:
        yield
    finally:
        _callback.reset(token)


def report_progress(percent: float, message: str) -> None:
    callback = _callback.get()
    if callback is not None:
        try:
            callback(max(0, min(100, int(percent))), message)
        except Exception:
            # Falhas na atualização visual não devem interromper a geração.
            pass


@dataclass
class ScanProgress:
    total: int
    done: int = 0


class QueueLogWriter:
    """Redireciona prints de uma thread de trabalho para a fila da interface."""

    def __init__(self, events: queue.Queue[tuple[str, object]], kind: str = "log"):
        self.events = events
        self.kind = kind

    def write(self, text: str) -> int:
        if text:
            self.events.put((self.kind, text))
        return len(text)

    def flush(self) -> None:
        pass

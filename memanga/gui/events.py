"""
Thread-safe event bus for GUI <-> worker communication.
Workers publish events from background threads; the main thread polls and dispatches.
"""

import logging
import queue
import threading
from typing import Any, Callable, Dict, List

logger = logging.getLogger(__name__)


class EventBus:
    """Simple publish/subscribe event bus backed by a thread-safe queue."""

    # Events handled per poll at most, so the UI stays responsive.
    POLL_CAP = 50

    def __init__(self):
        self._queue: queue.Queue = queue.Queue()
        self._subscribers: Dict[str, List[Callable]] = {}
        self._sub_lock = threading.Lock()
        self._last_error: str = ""

    def subscribe(self, event_type: str, callback: Callable):
        """Subscribe to an event type. Callback runs on the main thread."""
        with self._sub_lock:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: str, callback: Callable):
        """Remove a subscription."""
        with self._sub_lock:
            if event_type in self._subscribers:
                self._subscribers[event_type] = [
                    cb for cb in self._subscribers[event_type] if cb is not callback
                ]

    def publish(self, event_type: str, data: Any = None):
        """Publish an event (safe to call from any thread)."""
        self._queue.put((event_type, data))

    def poll(self) -> int:
        """Process pending events, at most ``POLL_CAP``; call from the main
        thread only. Returns how many were handled: fewer than
        ``POLL_CAP`` means the queue was found empty (FIFO, so everything
        published before this call has been handled)."""
        processed = 0
        while processed < self.POLL_CAP:
            try:
                event_type, data = self._queue.get_nowait()
            except queue.Empty:
                break
            # Snapshot subscriber list under lock
            with self._sub_lock:
                callbacks = list(self._subscribers.get(event_type, []))
            for callback in callbacks:
                try:
                    callback(data)
                except Exception as e:
                    # Log the error so it's not completely invisible
                    self._last_error = f"[{event_type}] {callback.__name__}: {e}"
                    logger.exception("Event handler error [%s] %s: %s",
                                     event_type, callback.__name__, e)
            processed += 1
        return processed

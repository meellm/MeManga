"""The tracker service's request results, handed to whoever follows each
request (the widget page's ``register_tracker_request`` and
``_on_tracker_request``).

The service keeps every result in a mailbox per request number and says
on the bus only that a request has news (``tracker_request_update``), so
no account name, sign-in address or pasted text travels on the bus. The
controller subscribes :meth:`TrackerRequests.on_request` to that event;
a view-model that started a request follows its number with a bound
method. A request nobody follows has its results taken and dropped.

The service may be given after the router is made (``use``): the
launcher builds the controller first and its tracker service next. An
update that arrives while there is no service cannot be delivered; that
is logged once, by request number only.

Receivers are held weakly: the router never keeps a view-model alive. No
Qt here.
"""

from __future__ import annotations

import inspect
import logging
import weakref
from typing import Any, Callable

logger = logging.getLogger("memanga.gui.quick")


class TrackerRequests:
    """Request number -> the bound method that takes its results."""

    def __init__(self, service: Any) -> None:
        self._service = service
        self._receivers: dict[int, weakref.WeakMethod] = {}
        self._said_unbound = False

    def use(self, service: Any) -> None:
        """Take results from ``service`` from now on (None: from none).
        Receivers are kept."""
        self._service = service

    def follow(self, rid: int, receiver: Callable[[Any], Any]) -> None:
        """Hand the results of request ``rid`` to ``receiver`` (a bound
        method, held weakly), one call per result, in order."""
        if not inspect.ismethod(receiver):
            raise TypeError("only a bound method can follow a tracker request")
        self._receivers[int(rid)] = weakref.WeakMethod(receiver)

    def drop(self, rid: Any) -> None:
        """Stop following ``rid``; its later results are dropped."""
        if isinstance(rid, int):
            self._receivers.pop(rid, None)

    def follows(self, rid: Any) -> bool:
        """Whether a live receiver follows ``rid``."""
        ref = self._receivers.get(rid) if isinstance(rid, int) else None
        return ref is not None and ref() is not None

    def on_request(self, data: Any) -> None:
        """``tracker_request_update``: take the request's results and hand
        each to its receiver. A receiver may stop following while it
        handles one; the rest are then dropped. A receiver that raises is
        logged by request number and kind only, and the next result is
        still handed over."""
        rid = data.get("request") if isinstance(data, dict) else None
        if isinstance(rid, bool) or not isinstance(rid, int):
            return
        service = self._service
        if service is None:
            if not self._said_unbound:
                self._said_unbound = True
                logger.error("Tracker results cannot be delivered: no service "
                             "(request %d)", rid)
            return
        for result in service.take(rid):
            ref = self._receivers.get(rid)
            receiver = ref() if ref is not None else None
            if receiver is None:
                self._receivers.pop(rid, None)
                return
            try:
                receiver(result)
            except Exception as error:
                logger.error("A result of tracker request %d (%s) was not handled (%s)",
                             rid, getattr(result, "kind", "?"), type(error).__name__)

    def close(self) -> None:
        """Forget every receiver."""
        self._receivers.clear()

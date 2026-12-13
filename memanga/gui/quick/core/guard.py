"""``@guarded``: an exception in a slot or event handler is logged and shown
as an error toast instead of escaping into Qt (where PySide prints it and
the interface carries on in an unknown state).
"""

from __future__ import annotations

import functools
import logging

from .. import runtime
from .errors import summarize_error

logger = logging.getLogger("memanga.gui.quick")


def guarded(fn):
    """Wrap ``fn``: on any Exception, log it with the function's name, show an
    error toast when the services are installed, and return None.

    Use under ``@Slot(...)``::

        @Slot(str)
        @guarded
        def open(self, key): ...
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as error:
            logger.exception("Unhandled error in %s", fn.__qualname__)
            try:
                toasts = getattr(runtime.services(), "toasts", None)
            except RuntimeError:
                toasts = None
            if toasts is not None:
                toasts.error(summarize_error(error))
            return None
    return wrapper

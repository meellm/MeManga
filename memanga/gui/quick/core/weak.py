"""A callback that does not keep its object alive: handed to longer-lived
owners (the dialog stack, the event bus) so no reference cycle runs back
to a view-model through them."""

from __future__ import annotations

import weakref
from typing import Any, Callable


class WeakCall:
    """Calls the bound method it was made from while that method's object
    exists; afterwards it does nothing and returns None."""

    __slots__ = ("_method",)

    def __init__(self, method: Callable[..., Any]) -> None:
        self._method = weakref.WeakMethod(method)

    def __call__(self, *args: Any) -> Any:
        method = self._method()
        return method(*args) if method is not None else None

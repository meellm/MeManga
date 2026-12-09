"""A small, typed bridge to the Objective-C runtime for the macOS window
chrome (``chrome_macos``): classes, selectors and messages with object,
integer and boolean arguments and results only (no structures, so
nothing differs between Intel and Apple silicon).

Each message is sent through ``objc_msgSend`` cast to the exact
prototype of that call; on Apple silicon a message must never go
through a variadic call. The library is loaded by ``load``, never at
import, so this module imports on every system.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from typing import Any, Callable, Iterable


class Runtime:
    """The runtime's three functions from the loaded library ``lib``.
    ``prototype`` makes a function type from a result type and argument
    types (``ctypes.CFUNCTYPE``)."""

    def __init__(self, lib: Any, prototype: Callable[..., Any] = ctypes.CFUNCTYPE) -> None:
        self._get_class = lib.objc_getClass
        self._get_class.restype = ctypes.c_void_p
        self._get_class.argtypes = [ctypes.c_char_p]
        self._register = lib.sel_registerName
        self._register.restype = ctypes.c_void_p
        self._register.argtypes = [ctypes.c_char_p]
        self._msg_send = ctypes.cast(lib.objc_msgSend, ctypes.c_void_p).value
        if not self._msg_send:
            raise OSError("objc_msgSend was not found")
        self._prototype = prototype
        self._selectors: dict[str, int] = {}

    def cls(self, name: str) -> int:
        """The class called ``name``; LookupError when it is not loaded."""
        pointer = self._get_class(name.encode("ascii"))
        if not pointer:
            raise LookupError(f"No Objective-C class {name}")
        return int(pointer)

    def sel(self, name: str) -> int:
        """The selector ``name`` (registered once)."""
        pointer = self._selectors.get(name)
        if pointer is None:
            pointer = self._register(name.encode("ascii"))
            if not pointer:
                raise LookupError(f"No Objective-C selector {name}")
            pointer = self._selectors[name] = int(pointer)
        return pointer

    def send(self, obj: int | None, selector: str, *args: Any, restype: Any = ctypes.c_void_p,
             argtypes: Iterable[Any] = ()) -> Any:
        """``[obj selector args…]`` with the result type ``restype`` (None
        for void) and one type per argument in ``argtypes``. A null
        receiver raises ValueError (the runtime would answer nil
        silently)."""
        if not obj:
            raise ValueError(f"-{selector} sent to a null object")
        types = tuple(argtypes)
        if len(types) != len(args):
            raise TypeError(f"-{selector} takes {len(types)} arguments, {len(args)} given")
        function = self._prototype(restype, ctypes.c_void_p, ctypes.c_void_p, *types)(
            self._msg_send)
        return function(obj, self.sel(selector), *args)

    def responds(self, obj: int | None, selector: str) -> bool:
        """Whether ``obj`` answers ``selector`` (False for a null one)."""
        if not obj:
            return False
        return bool(self.send(obj, "respondsToSelector:", self.sel(selector),
                              restype=ctypes.c_bool, argtypes=(ctypes.c_void_p,)))


def load(find: Callable[[str], str | None] = ctypes.util.find_library,
         cdll: Callable[[str], Any] = ctypes.CDLL,
         prototype: Callable[..., Any] = ctypes.CFUNCTYPE) -> Runtime:
    """The Objective-C runtime of this process; OSError when the library
    is not there (any system but macOS)."""
    path = find("objc")
    if not path:
        raise OSError("The Objective-C runtime library was not found")
    return Runtime(cdll(path), prototype)

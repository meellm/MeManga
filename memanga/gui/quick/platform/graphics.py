"""What the graphics stack offers, asked before Qt Quick picks a backend.

Qt Quick draws with Metal on macOS and falls back to OpenGL when Metal
has no device; that OpenGL is a slow software path. The hosted Intel
macOS runners do report a Metal device (a paravirtual one), yet the
first frame drawn with it never comes back and holds the main thread.
The self-test therefore uses Qt Quick's software renderer on an Intel
Mac and wherever Metal has no device: it checks that the interface
loads, not the GPU.
"""

from __future__ import annotations

import ctypes
import platform
import sys
from typing import Callable

METAL = "/System/Library/Frameworks/Metal.framework/Metal"
CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"


def metal_device_available(load: Callable[[str], object] = ctypes.CDLL) -> bool | None:
    """macOS: whether Metal has a default device. None on other systems
    or when Metal cannot be asked."""
    if sys.platform != "darwin":
        return None
    try:
        # Metal reports no device to a process without CoreGraphics.
        load(CORE_GRAPHICS)
        create = load(METAL).MTLCreateSystemDefaultDevice
        create.restype = ctypes.c_void_p
        create.argtypes = []
        device = create()
    except (OSError, AttributeError, TypeError):
        return None
    # The device object (one, owned by this process) is kept: releasing it
    # needs the Objective-C runtime and gains nothing in a self-test.
    return bool(device)


def software_reason(metal: bool | None, machine: str | None = None) -> str | None:
    """Why the self-test should draw with the software renderer on macOS,
    or None to keep Qt's choice. ``metal`` is
    :func:`metal_device_available`; ``machine`` the processor
    (``platform.machine()`` by default)."""
    if metal is False:
        return "no Metal device"
    if (machine if machine is not None else platform.machine()) == "x86_64":
        return "an Intel Mac"
    return None

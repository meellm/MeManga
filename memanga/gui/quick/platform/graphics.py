"""What the graphics stack offers, asked before Qt Quick picks a backend.

Qt Quick draws with Metal on macOS and falls back to OpenGL when Metal
has no device. Virtual machines without a GPU (CI runners on Intel) have
no Metal device, and their OpenGL is a slow software path. The self-test
then uses Qt Quick's software renderer instead: it checks that the
interface loads, not the GPU.
"""

from __future__ import annotations

import ctypes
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

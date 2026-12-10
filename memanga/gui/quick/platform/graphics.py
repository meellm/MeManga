"""What the graphics stack offers, asked before Qt Quick picks a backend.

Qt Quick draws with Metal on macOS and falls back to OpenGL when Metal
has no device; that OpenGL is a slow software path. The hosted Intel
macOS runners do report a Metal device (a paravirtual one), yet the
first frame drawn with it never comes back and holds the main thread.
The self-test therefore uses Qt Quick's software renderer on an Intel
Mac and wherever Metal has no device: it checks that the interface
loads, not the GPU. On an Intel Mac even the software renderer's first
frame never comes back through the window system, so there the
self-test also runs on Qt's offscreen platform (no window is shown).

On X11 Qt stops the process ("Could not initialize GLX") when the X
server offers the GLX extension but cannot back a window with it, for
example an X server without a GL driver. Without GLX, Qt's X11
integration tries EGL; when that fails too, Qt has no OpenGL and Qt
Quick stops the process ("Failed to initialize graphics backend for
OpenGL"). :func:`display_software_reason` asks the display, then Qt,
first, so the interface draws with the software renderer there instead.
"""

from __future__ import annotations

import ctypes
import platform
import sys
from typing import Callable, Mapping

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


def offscreen_reason(system: str | None = None, machine: str | None = None) -> str | None:
    """Why the self-test should run on Qt's offscreen platform, or None.
    ``system`` is ``sys.platform`` and ``machine`` the processor
    (``platform.machine()``) by default."""
    if (system if system is not None else sys.platform) != "darwin":
        return None
    if (machine if machine is not None else platform.machine()) == "x86_64":
        return "an Intel Mac"
    return None


# ── X11: GLX that cannot draw a window ──────────────────────────────

LIBX11 = "libX11.so.6"
LIBGL = "libGL.so.1"
# GL/glx.h.
GLX_WINDOW_BIT = 0x1
GLX_RGBA_BIT = 0x1
GLX_RED_SIZE = 8
GLX_GREEN_SIZE = 9
GLX_BLUE_SIZE = 10
GLX_DRAWABLE_TYPE = 0x8010
GLX_RENDER_TYPE = 0x8011
GLX_X_RENDERABLE = 0x8012
GLX_RGBA_TYPE = 0x8014
# The least Qt settles for once it has reduced the format it asks for.
WINDOW_CONFIG = (GLX_X_RENDERABLE, 1, GLX_DRAWABLE_TYPE, GLX_WINDOW_BIT,
                 GLX_RENDER_TYPE, GLX_RGBA_BIT, GLX_RED_SIZE, 1, GLX_GREEN_SIZE, 1,
                 GLX_BLUE_SIZE, 1, 0)
# Contexts tried before GLX is called unable to make one.
CONTEXT_TRIES = 4

_X_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


class XGlx:
    """The Xlib and GLX calls :func:`window_problem` makes (ctypes). X
    errors while it asks (a refused context) are ignored, not fatal."""

    def __init__(self, x11, gl) -> None:
        vp, i = ctypes.c_void_p, ctypes.c_int
        self._calls = {}
        for library, name, restype, argtypes in (
                (x11, "XOpenDisplay", vp, [ctypes.c_char_p]),
                (x11, "XCloseDisplay", i, [vp]),
                (x11, "XDefaultScreen", i, [vp]),
                (x11, "XSetErrorHandler", vp, [vp]),
                (x11, "XSync", i, [vp, i]),
                (x11, "XFree", i, [vp]),
                (gl, "glXQueryExtension", i, [vp, ctypes.POINTER(i), ctypes.POINTER(i)]),
                (gl, "glXChooseFBConfig", ctypes.POINTER(vp),
                 [vp, i, ctypes.POINTER(i), ctypes.POINTER(i)]),
                (gl, "glXGetVisualFromFBConfig", vp, [vp, vp]),
                (gl, "glXCreateNewContext", vp, [vp, vp, i, vp, i]),
                (gl, "glXDestroyContext", None, [vp, vp])):
            call = getattr(library, name)
            call.restype, call.argtypes = restype, argtypes
            self._calls[name] = call
        # Kept referenced while installed.
        self._handler = _X_ERROR_HANDLER(lambda display, event: 0)
        self._previous = None
        self._display = None
        self._configs = None

    @classmethod
    def load(cls, load: Callable[[str], object] = ctypes.CDLL) -> "XGlx | None":
        """None when Xlib or libGL cannot be loaded (Qt's GLX cannot either)."""
        try:
            return cls(load(LIBX11), load(LIBGL))
        except (OSError, AttributeError):
            return None

    def open(self) -> bool:
        call = self._calls
        self._previous = call["XSetErrorHandler"](ctypes.cast(self._handler, ctypes.c_void_p))
        self._display = call["XOpenDisplay"](None)
        return bool(self._display)

    def has_glx(self) -> bool:
        error, event = ctypes.c_int(), ctypes.c_int()
        return bool(self._calls["glXQueryExtension"](self._display, ctypes.byref(error),
                                                     ctypes.byref(event)))

    def window_configs(self) -> list:
        call = self._calls
        attributes = (ctypes.c_int * len(WINDOW_CONFIG))(*WINDOW_CONFIG)
        count = ctypes.c_int()
        self._configs = call["glXChooseFBConfig"](
            self._display, call["XDefaultScreen"](self._display), attributes,
            ctypes.byref(count))
        if not self._configs:
            return []
        return [self._configs[index] for index in range(count.value)]

    def has_visual(self, config) -> bool:
        visual = self._calls["glXGetVisualFromFBConfig"](self._display, config)
        if visual:
            self._calls["XFree"](visual)
        return bool(visual)

    def makes_context(self, config) -> bool:
        call = self._calls
        context = call["glXCreateNewContext"](self._display, config, GLX_RGBA_TYPE, None, 1)
        call["XSync"](self._display, 0)
        if context:
            call["glXDestroyContext"](self._display, context)
        return bool(context)

    def close(self) -> None:
        call = self._calls
        if self._display:
            if self._configs:
                call["XFree"](self._configs)
            call["XSync"](self._display, 0)
            call["XCloseDisplay"](self._display)
        self._display = self._configs = None
        call["XSetErrorHandler"](self._previous)


def window_problem(glx) -> str | None:
    """Why GLX cannot draw a window on the display ``glx`` (an
    :class:`XGlx`) opens, or None when it can. None too when the display
    cannot be opened or offers no GLX: Qt then uses no GLX either."""
    try:
        if not glx.open() or not glx.has_glx():
            return None
        configs = glx.window_configs()
        if not configs:
            return "GLX offers no configuration for a window"
        usable = [config for config in configs if glx.has_visual(config)]
        if not usable:
            return "GLX offers no visual for a window"
        if not any(glx.makes_context(config) for config in usable[:CONTEXT_TRIES]):
            return "GLX makes no OpenGL context"
        return None
    finally:
        glx.close()


def glx_problem(load: Callable[[str], object] = ctypes.CDLL) -> str | None:
    """:func:`window_problem` on this process's X display (``DISPLAY``)."""
    glx = XGlx.load(load)
    return window_problem(glx) if glx is not None else None


def qt_makes_opengl_context() -> bool:
    """Whether Qt's platform integration makes an OpenGL context (through
    GLX or, on an X server without GLX, EGL). Needs the application."""
    from PySide6.QtGui import QOpenGLContext

    context = QOpenGLContext()
    made = context.create()
    del context
    return bool(made)


def display_software_reason(platform_name: str, env: Mapping[str, str],
                            probe: Callable[[], str | None] = glx_problem,
                            opengl: Callable[[], bool] = qt_makes_opengl_context,
                            ) -> str | None:
    """Why Qt Quick should draw with its software renderer on the display
    Qt opened (``platform_name``: QGuiApplication.platformName()), or
    None to keep Qt's choice. Asked before the first window exists.

    Only X11 through its default GL integration is asked: there Qt stops
    the process when GLX cannot draw a window (``probe``), and when it has
    no OpenGL at all, neither GLX nor EGL (``opengl``, asked only once the
    display passed). On Windows Qt retries Direct3D with its WARP software
    device by itself, on macOS it falls back from Metal to OpenGL, and the
    offscreen platform already gets the software renderer. A backend
    chosen through Qt's own variables, or another X11 GL integration, is
    kept."""
    if platform_name != "xcb":
        return None
    if env.get("QT_QUICK_BACKEND") or env.get("QSG_RHI_BACKEND"):
        return None
    if env.get("QT_XCB_GL_INTEGRATION", "").strip().lower() not in ("", "xcb_glx"):
        return None
    problem = probe()
    if problem is not None:
        return problem
    if not opengl():
        return "neither GLX nor EGL makes an OpenGL context"
    return None

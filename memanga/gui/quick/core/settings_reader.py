"""The Reader tab's settings as data: the six reader defaults under the
keys the reader's "Use as default" writes (shown as what applies today to
a series with nothing of its own), the reader background (stored with the
theme, not in the config file), reading online, the click zones,
prefetching and removing a chapter after reading it (the widget's reader
group of ``_build_advanced`` and its part of ``_save``). No Qt here."""

from __future__ import annotations

import weakref
from typing import Any, Callable

from ..reader import options as reader_options
from ..reader.options import READER_OPTIONS, VIEW_MODES, resolve_mode, resolve_option
from . import settings_fields
from .appearance import READER_BACKGROUNDS
from .settings_fields import Field

TAB = "reader"
READ_ONLINE = "reader.read_online"
READ_ONLINE_EVENT = "read_online_changed"

# (value, label) per setting, the prototype's words.
MODE_LABELS = (("continuous", "Continuous scroll"), ("single", "Single page"),
               ("double", "Two-page spread"))
DIRECTION_LABELS = (("rtl", "Right to left"), ("ltr", "Left to right"))
FIT_LABELS = (("page", "Page"), ("width", "Width"), ("height", "Height"),
              ("original", "Original"))
STRIP_LABELS = (("narrow", "Narrow"), ("medium", "Medium"), ("wide", "Wide"),
                ("window", "Window"))
GAP_LABELS = (("none", "None"), ("small", "Small"))
BACKGROUND_LABELS = (("theme", "Follow theme"), ("dark", "Always dark"))

# The appearance object the reader background is read from and written
# to (the latest settings draft's; held weakly).
_appearance: dict[str, Any] = {"ref": None}


def _current_appearance() -> Any:
    ref = _appearance["ref"]
    return ref() if ref is not None else None


def _load_background(config: Any) -> str:
    appearance = _current_appearance()
    value = str(getattr(appearance, "readerBackground", "")) if appearance is not None else ""
    return value if value in READER_BACKGROUNDS else READER_BACKGROUNDS[0]


def _write_background(config: Any, value: Any) -> None:
    appearance = _current_appearance()
    if appearance is not None:
        appearance.setReaderBackground(str(value))


def _option(option: str) -> Callable[[Any], Any]:
    def load(config: Any) -> Any:
        return resolve_option(config, "", option)
    return load


def _flag(name: str, path: str, default: bool) -> Callable[[Any], bool]:
    """The config's property ``name`` where it has one, else the stored
    value when it is a real bool, else ``default``."""
    def load(config: Any) -> bool:
        value = getattr(config, name, None)
        if isinstance(value, bool):
            return value
        value = config.get(path)
        return value if isinstance(value, bool) else default
    return load


def _read_online(config: Any) -> bool:
    value = config.get(READ_ONLINE, True)
    return value if isinstance(value, bool) else True


def _global(option: str) -> str:
    return READER_OPTIONS[option][1]


def _choices(option: str) -> tuple:
    return tuple(READER_OPTIONS[option][3])


FIELDS = (
    Field("reader_mode", TAB, reader_options.GLOBAL_MODE_KEY, "choice", default="continuous",
          choices=VIEW_MODES, load=lambda config: resolve_mode(config, "")),
    Field("reader_direction", TAB, _global("direction"), "choice", default="rtl",
          choices=_choices("direction"), load=_option("direction")),
    Field("reader_fit", TAB, _global("fit"), "choice", default=READER_OPTIONS["fit"][2],
          choices=_choices("fit"), load=_option("fit")),
    Field("reader_cover_alone", TAB, _global("cover_alone"), "bool", default=True,
          load=_option("cover_alone")),
    Field("reader_strip_width", TAB, _global("strip_width"), "choice", default="medium",
          choices=_choices("strip_width"), load=_option("strip_width")),
    Field("reader_page_gap", TAB, _global("page_gap"), "choice", default="none",
          choices=_choices("page_gap"), load=_option("page_gap")),
    Field("reader_background", TAB, "", "choice", default=READER_BACKGROUNDS[0],
          choices=READER_BACKGROUNDS, load=_load_background, write=_write_background),
    Field("read_online", TAB, READ_ONLINE, "bool", default=True, load=_read_online),
    Field("click_zones", TAB, "reader.click_zones", "bool", default=True,
          load=_flag("reader_click_zones", "reader.click_zones", True)),
    Field("prefetch_next", TAB, "gui.reader_prefetch_next", "bool", default=False,
          load=_flag("reader_prefetch_enabled", "gui.reader_prefetch_next", False)),
    Field("remove_after_read", TAB, "reader.remove_after_read", "bool", default=False,
          load=_flag("reader_remove_after_read", "reader.remove_after_read", False)),
)


def register(appearance: Any = None) -> None:
    """Add the Reader fields to the registry (once; a later call only
    hands over the appearance object the background goes to)."""
    _appearance["ref"] = weakref.ref(appearance) if appearance is not None else None
    if all(settings_fields.FIELDS.get(field.key) is field for field in FIELDS):
        return
    settings_fields.register(*FIELDS)


def choices(labels: tuple) -> list[dict]:
    """``[{value, label}]`` for a segmented control."""
    return [{"value": value, "label": label} for value, label in labels]

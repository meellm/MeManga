"""The Trackers tab's settings as data: automatic sending and the two
client IDs (the widget's ``_load_trackers_into_widgets``,
``_tracker_settings`` and the tracker part of ``_save``). A saved client
ID that fails its check is not shown and is kept by a save that leaves
its field empty; a typed one that fails it stops the save with the
check's sentence. No Qt here."""

from __future__ import annotations

from typing import Any, Callable

from ... import tracker_texts as TT
from . import settings_fields
from .settings_fields import Field

TAB = "trackers"
AUTO_SYNC = "trackers.auto_sync"
CLIENT_IDS = {provider: f"trackers.{provider}.client_id" for provider in TT.PROVIDERS}
# The reason a drain is asked for after automatic sending was turned on.
DRAIN_REASON = "connect"


def saved_text(config: Any, path: str) -> str:
    value = config.get(path, "")
    return value if isinstance(value, str) else ""


def id_problem(provider: str, value: Any) -> str:
    """Why ``value`` cannot be ``provider``'s client ID, or ""."""
    from ....trackers.auth import client_id_problem

    return client_id_problem(provider, value) or ""


def usable_id(config: Any, provider: str) -> str:
    """The saved client ID when it passes its check, else ""."""
    saved = saved_text(config, CLIENT_IDS[provider])
    return saved if saved and not id_problem(provider, saved) else ""


def _load_auto_sync(config: Any) -> bool:
    return config.get(AUTO_SYNC, True) is not False


def _load_id(provider: str) -> Callable[[Any], str]:
    def load(config: Any) -> str:
        return usable_id(config, provider)
    return load


def _stripped(value: Any, draft: dict | None = None) -> tuple[str, str]:
    return ("" if value is None else str(value)).strip(), ""


def _typed_problem(provider: str) -> Callable[[Any, dict], str]:
    def problem(value: Any, draft: dict) -> str:
        text = ("" if value is None else str(value)).strip()
        return id_problem(provider, text) if text else ""
    return problem


def _write_id(provider: str) -> Callable[[Any, Any], None]:
    path = CLIENT_IDS[provider]

    def write(config: Any, value: Any) -> None:
        text = ("" if value is None else str(value)).strip()
        saved = saved_text(config, path)
        if not text and saved and id_problem(provider, saved):
            return  # the empty field stands for the unusable saved one
        config.set(path, text)
    return write


FIELDS = (
    Field(AUTO_SYNC, TAB, AUTO_SYNC, "bool", default=True, load=_load_auto_sync),
    *(Field(key, TAB, key, "str", default="", load=_load_id(provider),
            normalise=_stripped, problem=_typed_problem(provider), write=_write_id(provider))
      for provider, key in CLIENT_IDS.items()),
)
KEYS = tuple(field.key for field in FIELDS)


def register() -> None:
    """Add the Trackers fields to the registry (once; a second call does
    nothing)."""
    if all(settings_fields.FIELDS.get(field.key) is field for field in FIELDS):
        return
    settings_fields.register(*FIELDS)


def reset(config: Any) -> None:
    """After "Reset to defaults": automatic sending is on again. The
    client IDs keep their saved values."""
    if config.get(AUTO_SYNC, True) is False:
        config.set(AUTO_SYNC, True)
        config.save()


def drain_after_save(controller: Any, values: dict) -> bool:
    """After a save that turned automatic sending on: the updates that
    waited are sent (the widget's ``request_drain("connect")``). Returns
    whether a drain was asked for."""
    service = getattr(controller, "trackers", None)
    if service is None or values.get(AUTO_SYNC) is not True:
        return False
    return bool(service.request_drain(DRAIN_REASON))

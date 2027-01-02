"""Summary helpers for ``memanga status`` (issue #373)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from .cron import parse_schedule_time

HEALTH_STATUSES = ("ok", "warning", "error")


def source_health_counts(state: Any) -> Dict[str, int]:
    """Counts of saved source-health probe results by status."""
    counts = dict.fromkeys(HEALTH_STATUSES, 0)
    for entry in state.get_all_source_health().values():
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def next_scheduled_run(
    cron_enabled: bool,
    cron_time: str,
    now: Optional[datetime] = None,
) -> Optional[str]:
    """Next daily run timestamp for ``cron.time`` when scheduling is enabled."""
    if not cron_enabled:
        return None
    parsed = parse_schedule_time(cron_time)
    if parsed is None:
        return None
    hour, minute = parsed
    current = now if now is not None else datetime.now()
    candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= current:
        candidate += timedelta(days=1)
    return candidate.strftime("%Y-%m-%d %H:%M")


def format_source_health(counts: Dict[str, int], styles: Dict[str, str]) -> str:
    """Rich-styled one-line summary for non-zero source-health counts."""
    parts = [
        f"[{styles[status]}]{counts[status]} {status}[/]"
        for status in HEALTH_STATUSES
        if counts.get(status, 0) > 0
    ]
    return ", ".join(parts)


def status_summary_fields(config: Any, state: Any) -> Dict[str, Any]:
    """Scheduling and source-health fields for ``status --json``."""
    cron_enabled = bool(config.get("cron.enabled"))
    cron_time = config.get("cron.time", "06:00")
    return {
        "cron": {
            "enabled": cron_enabled,
            "time": cron_time,
        },
        "next_scheduled_run": next_scheduled_run(cron_enabled, cron_time),
        "source_health": source_health_counts(state),
    }


def add_status_summary_rows(
    table: Any,
    config: Any,
    state: Any,
    styles: Dict[str, str],
    esc: Any,
) -> None:
    """Append scheduling and saved source-health rows to the status table."""
    cron_enabled = bool(config.get("cron.enabled"))
    cron_time = config.get("cron.time", "06:00")
    cron_status = "enabled" if cron_enabled else "disabled"
    table.add_row(
        "Cron",
        f"[{'green' if cron_enabled else 'dim'}]{cron_status}[/] ({esc(cron_time)})",
    )
    next_run = next_scheduled_run(cron_enabled, cron_time)
    if next_run is not None:
        table.add_row("Next run", esc(next_run))
    health_summary = format_source_health(source_health_counts(state), styles)
    if health_summary:
        table.add_row("Source health", health_summary)

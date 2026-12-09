"""What every seam offers."""

from __future__ import annotations

from typing import Protocol


class Seam(Protocol):
    """``available``: the seam can answer; ``reason``: why not, else ""."""

    available: bool
    reason: str

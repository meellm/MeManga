"""Where the interface asks about things the core does not expose as
such yet (a source's language): one object per question, each saying
whether it can answer (``available``) and, when not, why (``reason``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .languages import Languages


@dataclass
class Seams:
    """The seams of one run."""

    languages: Languages = field(default_factory=Languages)

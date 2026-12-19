"""Where the interface asks about things the core does not expose as
such yet (a source's language, finding a series by name, reading a
chapter online, scraper updates, a series' entry on a tracker): one
object per question, each saying whether it can answer (``available``)
and, when not, why (``reason``). A seam shipped as a sample until its
real backend exists sets ``STUB`` (see ``runtime.stub_seams``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .add_by_name import SearchAddByName
from .languages import Languages
from .read_online import SourceReadOnline
from .scraper_updates import ReleaseScraperUpdates
from .tracker_matches import ServiceTrackerMatches


@dataclass
class Seams:
    """The seams of one run."""

    languages: Languages = field(default_factory=Languages)
    add_by_name: object = field(default_factory=SearchAddByName)
    read_online: object = field(default_factory=SourceReadOnline)
    scraper_updates: object = field(default_factory=ReleaseScraperUpdates)
    tracker_matches: object = field(default_factory=ServiceTrackerMatches)

    def stubs(self) -> list[str]:
        """The names of the seams still shipped as samples, in field order."""
        return [name for name in self.__dataclass_fields__
                if getattr(getattr(self, name), "STUB", False)]

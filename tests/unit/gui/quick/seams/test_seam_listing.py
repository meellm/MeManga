"""The seams still shipped as samples, pinned.

Removing a name here needs the real backend for that seam (its ``STUB``
turns False). Adding one needs a design decision: a new sample is a
feature the interface shows before the core can answer it."""

from __future__ import annotations

from memanga.gui.quick.seams import Seams

SAMPLES = ["add_by_name", "read_online", "scraper_updates", "tracker_matches"]


def test_the_samples_are_exactly_these():
    assert Seams().stubs() == SAMPLES


def test_every_other_seam_answers_for_real():
    seams = Seams()
    for name in seams.__dataclass_fields__:
        if name not in SAMPLES:
            assert getattr(getattr(seams, name), "STUB", False) is False, name

"""One error for whatever goes wrong while a source is asked something.

A site can fail in any way: no network, a refusal, or a page that changed so the
scraper trips over it. Callers that carry on without the source catch SourceFailed
and nothing else, so a mistake in their own code still shows.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)


class SourceFailed(Exception):
    """A source did not answer usefully. The original error is its cause."""


@contextmanager
def asking(source: str) -> Iterator[None]:
    """Turn any error inside the block into SourceFailed; its traceback goes to the debug log."""
    try:
        yield
    except Exception as error:
        logger.debug("%s failed", source, exc_info=True)
        raise SourceFailed(f"{source}: {error}") from error

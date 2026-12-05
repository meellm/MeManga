"""Exceptions raised by the download engine."""


class DownloaderError(Exception):
    """Base exception for downloader errors.

    Incomplete-download failures carry structured detail so callers can
    record/act on them without parsing the message string:
    ``failed_pages`` (1-indexed page numbers) and ``total_pages``.
    Both are ``None`` for errors unrelated to per-page failures.
    """

    def __init__(self, message, failed_pages=None, total_pages=None):
        super().__init__(message)
        self.failed_pages = failed_pages
        self.total_pages = total_pages


class SourceUnavailableError(DownloaderError):
    """The source asked us to wait (HTTP 429, or 503 with Retry-After) and
    the chapter could not be completed without sending it more requests.

    Not a failed chapter: nothing is recorded for it, and it is tried
    again once ``retry_after`` seconds (time left on the host's request
    to wait) have passed. ``host`` is the host that refused.
    """

    def __init__(self, message, host="", retry_after=None,
                 failed_pages=None, total_pages=None):
        super().__init__(message, failed_pages=failed_pages,
                         total_pages=total_pages)
        self.host = host
        self.retry_after = retry_after

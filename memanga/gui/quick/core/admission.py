"""What a finished check queues, and the one toast that says so.

Ported from the widget interface's Downloads page (``_on_check_complete``,
``_admit`` and ``_on_check_error``), same rules and texts: there the page
always existed; here pages are built on demand, so the controller owns
the admission. Runs on the GUI thread only. No Qt.
"""

from __future__ import annotations

from typing import Any

from ....perf import timed
from ...counts import plural
from ...workers import admission_message, check_failed_outright
from .errors import summarize_error


class Admission:
    """Queues the chapters a check found: auto-mode series by themselves,
    everything an explicit request named ("Download all", "Download
    again", "Retry failed")."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller
        # A "Retry failed" check is running (its action waits for it).
        self.retry_pending = False

    # ── check events ────────────────────────────────────────────────

    def on_check_error(self, data) -> None:
        # Issue #107: correlated background checks (request_id set, e.g.
        # the reader prefetch fallback) fail silently -- only checks the
        # user initiated toast here.
        if data.get("request_id") is not None:
            return
        title = data.get("title", "")
        error = data.get("error", "Unknown error")
        # Issue #342: the controller records the full error in Notifications.
        self._controller.toast(
            f"Error: {summarize_error(title, 40)}: "
            f"{summarize_error(error, 50)} (details in Notifications)", "error")

    def on_check_complete(self, data) -> None:
        controller = self._controller
        if controller.closing:
            # Closing: a result from before the stop queues nothing.
            return
        if data.get("request_id") is not None:
            return
        if data.get("retry_failed"):
            # The Retry failed check has ended, however it went.
            self.retry_pending = False
        if check_failed_outright(data):
            return  # its error toast already says why
        if data.get("cancelled"):
            return  # "Cancel all" came while it was listing
        results = data.get("results", [])
        # Set by an explicit "Download All" / "Download from chapter" action.
        # Such a request must queue the resolved chapters regardless of mode;
        # the background sweep only auto-queues auto-mode manga.
        queue_all = data.get("queue_all", False)
        # An explicit redownload ("Download from chapter" with "Skip
        # chapters already downloaded" off) asked for recorded chapters too;
        # so does "Retry failed" (a failed redownload keeps its old copy).
        redownload = queue_all and data.get("redownload", False)
        retry_failed = queue_all and data.get("retry_failed", False)
        # One mode policy for the CLI and the app (#341).
        from ....chapter_pipeline import manga_auto_downloads

        # Manual-mode manga surface their badge and per-chapter downloads on
        # the series page and are not auto-queued by the background sweep,
        # but an explicit download request (queue_all) does queue them.
        if queue_all:
            to_queue = [r for r in results if r.get("chapters")]
        else:
            to_queue = [
                r for r in results
                if manga_auto_downloads(r["manga"]) and r.get("chapters")
            ]

        if not to_queue:
            if queue_all:
                # Explicit request resolved nothing to download (e.g. every
                # chapter is already on disk): say which.
                controller.toast(admission_message(
                    0,
                    saved=sum(r.get("saved", 0) for r in results),
                    listed=sum(r.get("listed", 0) for r in results),
                    not_listed=sum(r.get("not_listed", 0) for r in results),
                    retry_failed=retry_failed,
                ), "info")
                return
            # Background sweep: distinguish "nothing found" from "found, but
            # waiting for the user to download from the series page".
            manual_with_new = sum(
                len(r["chapters"]) for r in results
                if not manga_auto_downloads(r["manga"]) and r.get("chapters")
            )
            if manual_with_new:
                controller.toast(
                    f"{plural(manual_with_new, 'new chapter')} available — open the manga "
                    "to download",
                    "info")
            else:
                controller.toast("No new chapters found", "info")
            return

        with timed("downloads.admit"):
            counts = self.admit(to_queue, results, queue_all=queue_all,
                                redownload=redownload, retry_failed=retry_failed)
        # One statement, after admission, from what really happened.
        controller.toast(counts["message"], "success")

    # ── admission ───────────────────────────────────────────────────

    def admit(self, to_queue, results, *, queue_all, redownload,
              retry_failed) -> dict:
        """Queue the selected chapters of ``to_queue``; returns the counts
        and the admission ``message`` (counts over all ``results``: a manga
        with nothing left to queue still has saved or unlisted chapters).
        Per manga once: the downloaded set and the Kindle settings. Each
        admitted attempt joins one download batch (the app's one summary
        for this request)."""
        from ....chapter_pipeline import manga_auto_downloads
        from ....email_settings import app_password_reader, kindle_delivery_settings
        controller = self._controller
        worker = controller.worker
        config = controller.config
        state = controller.state
        delivery = config.delivery
        naming_template = delivery.naming_template
        # The live section: turning the hook off also stops queued chapters.
        post_processing = config.get("delivery.post_processing")
        delete_after_send = delivery.delete_after_send
        skip_saved = not (redownload or retry_failed)
        # Chapters already queued or running, before this request.
        pending = {task_id for task_id, flag in worker.active_tasks.items()
                   if not flag.is_set()}

        saved_now = 0
        jobs = []
        auto_batches: dict[str, dict[str, object]] = {}
        # Read on the download thread when a chapter is sent.
        read_password = app_password_reader(config)
        for r in to_queue:
            manga = r["manga"]
            m_title = manga.get("title", "")
            is_auto = manga_auto_downloads(manga)
            # Read once per manga in every mode: it decides the skip and,
            # for a redownload, which admitted chapters are downloaded again.
            downloaded = set(state.get_downloaded_chapters(m_title))
            kindle_cfg = kindle_delivery_settings(config, manga,
                                                  resolve_password=False)
            for ch in r["chapters"]:
                # Issue #15: never re-queue a chapter that's already on
                # disk (one saved since the listing included). A
                # redownload or Retry failed is the caller that asked.
                if skip_saved and str(ch.number) in downloaded:
                    saved_now += 1
                    if is_auto:
                        batch = auto_batches.setdefault(
                            m_title, {"task_ids": [], "resolved": 0}
                        )
                        batch["resolved"] += 1
                    continue

                jobs.append({
                    "manga": manga,
                    "chapter": ch,
                    "kindle_cfg": kindle_cfg,
                    "task_id": f"{m_title}:{ch.number}",
                    "saved_before": str(ch.number) in downloaded,
                })

                if is_auto:
                    batch = auto_batches.setdefault(
                        m_title, {"task_ids": [], "resolved": 0}
                    )
                    batch["task_ids"].append(jobs[-1]["task_id"])

        # Worker task ids follow the title:chapter-number contract. Register
        # every expected auto task before enqueue so even an immediate terminal
        # event can settle the batch.
        for title, batch in auto_batches.items():
            controller.new_chapters.register_new_chapter_batch(
                title,
                task_ids=batch["task_ids"],
                already_resolved=batch["resolved"],
            )

        queued = already_queued = not_queued = again = 0
        titles = []
        batches = controller.batches
        batch_id = batches.begin_download_batch()
        try:
            for job in jobs:
                task_id = worker.download_chapter(
                    manga=job["manga"], chapter=job["chapter"],
                    output_dir=config.download_dir,
                    output_format=config.output_format,
                    state=state, kindle_cfg=job["kindle_cfg"],
                    naming_template=naming_template,
                    post_processing=post_processing,
                    allow_partial=config.partial_enabled,
                    partial_threshold=config.partial_threshold,
                    delete_after_send=delete_after_send,
                    # Download all / from chapter: the user asked for these.
                    explicit=queue_all,
                    app_password=read_password,
                )
                if task_id:
                    queued += 1
                    if job["saved_before"]:
                        again += 1
                    title = job["manga"].get("title", "")
                    if title not in titles:
                        titles.append(title)
                    batches.add_batch_member(
                        batch_id, task_id,
                        worker.last_admitted_attempt(task_id))
                elif job["task_id"] in pending:
                    already_queued += 1
                else:
                    not_queued += 1
        finally:
            label = titles[0] if len(titles) == 1 else f"{len(titles)} manga"
            batches.end_download_batch(batch_id, label)
            # Once per request, after admission: counts of queued work
            # (the sidebar's Downloads badge) are read again. Their
            # check_complete refresh ran before anything was queued.
            controller.events.publish("downloads_admitted", {"queued": queued})

        saved = saved_now
        if queue_all and skip_saved:
            saved += sum(r.get("saved", 0) for r in results)
        counts = {
            "queued": queued, "already_queued": already_queued, "saved": saved,
            "not_queued": not_queued, "again": again,
            "selected": sum(len(r["chapters"]) for r in to_queue),
            "listed": sum(r.get("listed", 0) for r in results),
            "not_listed": sum(r.get("not_listed", 0) for r in results),
        }
        counts["message"] = admission_message(
            queued, already_queued=already_queued, saved=saved,
            not_queued=not_queued, selected=counts["selected"],
            listed=counts["listed"], not_listed=counts["not_listed"],
            explicit=queue_all, again=again, retry_failed=retry_failed,
        )
        return counts

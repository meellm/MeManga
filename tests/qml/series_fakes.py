"""A small controller for the series page tests: a real State and event
bus, a config that records saves and can fail them, a worker that records
checks, chapter downloads (each admitted, with an attempt id) and Kindle
resends, and download batches that record their members."""

from __future__ import annotations

import copy
from types import SimpleNamespace


class Config:
    """The config calls the series page makes. ``fail`` makes saves raise."""

    def __init__(self, values, delivery_mode="folder", kindle_email=""):
        self.values = values
        self.saves = 0
        self.fail = False
        self.output_format = "epub"
        self.delivery_mode = delivery_mode
        self.kindle_email = kindle_email
        self.download_dir = "downloads"
        self.partial_enabled = False
        self.partial_threshold = 0.0
        self.delivery = SimpleNamespace(naming_template="", delete_after_send=False)

    @property
    def email_enabled(self):
        return self.delivery_mode == "email" and bool(self.kindle_email)

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        if self.fail:
            raise OSError("disk full")
        self.saves += 1

    def update_manga(self, title, mutator):
        for entry in self.values.get("manga", []):
            if entry.get("title") == title:
                result = mutator(entry)
                if result is None or result:
                    self.save()
                return True
        return False

    def entry(self, title):
        return next(m for m in self.values["manga"] if m["title"] == title)


class Worker:
    def __init__(self):
        self.checks = []
        self.downloads = []
        self.resends = []
        self.pending = set()
        self.admitted = None

    def check_updates(self, manga, state, config, **options):
        self.checks.append(([m["title"] for m in manga], options))

    def is_pending(self, task_id):
        return task_id in self.pending

    def download_chapter(self, manga, chapter, **options):
        self.downloads.append((manga["title"], chapter.number))
        self.admitted = (f"{manga['title']}:{chapter.number}", len(self.downloads))

    def last_admitted_attempt(self, task_id=None):
        if self.admitted is None or (task_id is not None and self.admitted[0] != task_id):
            return None
        return self.admitted[1]

    def send_pending(self, manga, chapter_number, state, kindle_cfg, **options):
        self.resends.append((manga["title"], str(chapter_number)))


class Batches:
    """One list of (label, members) per ended batch."""

    def __init__(self):
        self.ended = []
        self._open = {}

    def begin_download_batch(self):
        batch = len(self.ended) + len(self._open) + 1
        self._open[batch] = []
        return batch

    def add_batch_member(self, batch, task_id, attempt):
        self._open[batch].append(task_id)

    def end_download_batch(self, batch, label=""):
        self.ended.append((label, self._open.pop(batch)))


def chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangadex.org", "source_url": "",
             "url": f"https://mangadex.org/chapter/{n}"} for n in numbers]


def install(quick_services, state, library, read_online=None, **config_options):
    """A DetailViewModel over a fake controller, in place of the services'
    one (before the window loads); ``read_online``: its online reading
    seam."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.detail import DetailViewModel

    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": copy.deepcopy(list(library))}, **config_options), state=state,
        events=EventBus(), worker=Worker(), network=SimpleNamespace(is_online=True),
        batches=Batches(),
        closing=False, toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.detail.close()
    vm = DetailViewModel(controller, quick_services.nav, dialogs=quick_services.dialogs,
                         read_online=read_online)
    quick_services.detail = vm
    return SimpleNamespace(vm=vm, controller=controller, toasts=toasts,
                           nav=quick_services.nav)

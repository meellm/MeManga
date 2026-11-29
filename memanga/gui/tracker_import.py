"""The app's import from the trackers: one session over an import plan.

The plan is the engine's (``memanga.trackers.importer``), made on the
tracker thread by :func:`make_session`. The Qt thread then reads rows as
plain :class:`RowView` values and changes them only through the session,
which changes them only through the plan's own methods: the app adds no
rule about what a row may be. Import runs the engine's ``apply_plan``
unchanged, on the tracker thread.

The engine is imported inside the functions that run on the tracker
thread; the Qt thread calls methods of objects made there and never
imports it. No PySide6 here.

A view holds facts and codes, never an engine sentence. The texts are
``tracker_import_texts``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from typing import Any, Dict, Iterable, List, Optional, Tuple

# RowView.auto: what the auto-download control of a row is.
AUTO_ABSENT = "absent"  # creates nothing, or not "reading": no control
AUTO_MANUAL_ONLY = "manual_only"  # dropped on the followed tracker
AUTO_BLOCKED = "blocked"  # reading, but a rule refuses it (auto_issue)
AUTO_OFF = "off"
AUTO_ON = "on"
AUTO_STATES = (AUTO_ABSENT, AUTO_MANUAL_ONLY, AUTO_BLOCKED, AUTO_OFF, AUTO_ON)

# RowView.follow_basis beside the engine's own (single, preferred, later,
# undecided): the user chose the followed tracker.
BASIS_CHOSEN = "chosen"

# EditResult.code beside the engine's issue codes.
BUSY = "busy"  # an Import is running: nothing can be changed
NO_ROW = "no_row"  # a key the plan does not have


@dataclass(frozen=True)
class RowView:
    """One row as plain values. ``index`` is the row's fixed position in
    the plan; ``status`` is the local status a new series would get and
    ``lists`` hold each tracker's raw values; ``here`` is the progress of
    the series it links to (or is linked to), as read when the session
    was made."""

    key: str
    index: int
    title: str
    titles: Tuple[str, ...]
    novel: bool
    lists: Tuple[Tuple[str, str, bool, int, Optional[int], Optional[int]], ...]
    match: str
    skip: Optional[str]
    candidates: Tuple[str, ...]
    conflict: bool
    follow: str
    follow_basis: str
    status: Optional[str]
    dropped: bool
    progress: int
    select: bool
    select_issue: Optional[str]
    creates: bool
    links: bool
    link_to: Optional[str]
    here: Optional[int]
    source_url: Optional[str]
    source_host: Optional[str]
    can_source: bool
    auto_download: bool
    auto: str
    auto_issue: Optional[str]


@dataclass(frozen=True)
class EditResult:
    """What an edit did. ``ok`` False: nothing was changed, ``code`` says
    why and ``key`` names the row it is about. ``auto_off``: auto-download
    was switched off beside the edit. ``changed``: the keys to draw again.
    ``refused``: rows a bulk edit left as they were."""

    ok: bool
    code: Optional[str] = None
    key: Optional[str] = None
    auto_off: bool = False
    changed: Tuple[str, ...] = ()
    refused: int = 0


@dataclass(frozen=True)
class Issue:
    code: str
    key: Optional[str]


def make_session(config: Any, state: Any, fetched: Any, now: Any) -> "ImportSession":
    """The plan for ``fetched`` and its session. Tracker thread only:
    imports the engine and reads the library."""
    # Loaded here, on the tracker thread, so the Qt thread's address and
    # title checks through the plan load nothing.
    from ..downloader import sources  # noqa: F401
    from ..trackers import importer

    plan = importer.build_plan(config, state, fetched, now=now)
    targets = set()
    for row in plan.rows:
        targets.update(row.candidates)
    here = {title: state.library.get_progress(title) for title in sorted(targets)}
    truncated = tuple(
        (provider, len(listed.items))
        for provider, listed in fetched.lists.items()
        if listed.possibly_truncated
    )
    return ImportSession(importer, plan, here=here, truncated=truncated)


class ImportSession:
    """The Qt thread's handle on one plan during review. Every edit is
    whole or absent: one ``Plan.change``, then ``Plan.problem()``; a rule
    over the whole plan puts the old values back. The only change the
    session adds beside an edit is switching auto-download off, and it
    says so (``auto_off``). While frozen (an Import is running) every
    edit returns ``busy``."""

    def __init__(
        self,
        engine: Any,
        plan: Any,
        *,
        here: Dict[str, Optional[int]],
        truncated: Tuple[Tuple[str, int], ...] = (),
    ):
        self._engine = engine
        self._plan = plan
        self._here = dict(here)
        self._lock = threading.Lock()
        self._frozen = False
        self._index = {row.key: n for n, row in enumerate(plan.rows)}
        self._keys = tuple(row.key for row in plan.rows)
        self._defaults = {
            row.key: engine.follow_basis(row.remote)[::2] for row in plan.rows
        }  # key -> (default follow, basis)
        # Library series among the rows already linked here: a series linked
        # on both trackers gives one row per tracker entry. Linked rows
        # cannot be edited, so this is counted once.
        self._refresh_series = len({
            row.candidates[0] for row in plan.rows
            if row.match == engine.LINKED and row.candidates
        })
        # The choices the plan had when it was made, for changes().
        self._made = {
            row.key: (row.select, row.title, row.link_to, row.follow) for row in plan.rows
        }
        self.providers: Tuple[str, ...] = tuple(plan.connections)
        self.truncated = truncated
        self.read_at: str = plan.created_at
        self.size = len(plan.rows)
        self.edited = False

    # ── Reading ────────────────────────────────────────────────────────

    def keys(self) -> Tuple[str, ...]:
        return self._keys

    def view(self, key: str) -> RowView:
        engine = self._engine
        plan = self._plan
        row = plan.row(key)
        # The series it links to (or is linked to) gives its title here;
        # else the title it would get, else the list's first one.
        target = row.link_to
        if row.match == engine.LINKED and row.candidates:
            target = row.candidates[0]
        if target is not None:
            title = target
        elif row.new_title is not None:
            title = row.new_title
        else:
            title = row.titles[0] if row.titles else ""
        default, basis = self._defaults[key]
        if row.follow != default:
            basis = BASIS_CHOSEN
        could_create = row.match in engine._CAN_CREATE and row.link_to is None
        auto_issue = plan.auto_download_issue(key)
        if not could_create:
            auto = AUTO_ABSENT
        elif row.dropped:
            auto = AUTO_MANUAL_ONLY
        elif row.status != engine.READING:
            auto = AUTO_ABSENT
        elif row.auto_download:
            auto = AUTO_ON
        elif auto_issue is not None:
            auto = AUTO_BLOCKED
        else:
            auto = AUTO_OFF
        lists = tuple(
            (p, e.status, e.repeating, e.progress, e.total, e.updated_at)
            for p, e in ((p, row.remote[p]) for p in row.providers)
        )
        return RowView(
            key=row.key,
            index=self._index[row.key],
            title=title,
            titles=tuple(row.titles),
            novel=row.format in engine.NOVEL_FORMATS,
            lists=lists,
            match=row.match,
            skip=engine.skip_code(row),
            candidates=tuple(row.candidates),
            conflict=row.conflict,
            follow=row.follow,
            follow_basis=basis,
            status=row.status,
            dropped=row.dropped,
            progress=row.progress,
            select=row.select,
            select_issue=plan.select_issue(key),
            creates=row.creates,
            links=row.links,
            link_to=row.link_to,
            here=self._here.get(target) if target is not None else None,
            source_url=row.source_url,
            source_host=(
                engine._source_host(row.source_url) if row.source_url else None
            ),
            can_source=could_create,
            auto_download=row.auto_download,
            auto=auto,
            auto_issue=auto_issue,
        )

    def totals(self) -> Dict[str, int]:
        t = self._plan.totals()
        return {
            "add": t.add,
            "link": t.link,
            "auto_download": t.auto_download,
            "refresh": t.refresh,
        }

    def refreshed_series(self) -> int:
        """How many library series Import refreshes the stored tracker
        details of. ``totals()["refresh"]`` (the engine's) counts tracker
        entries instead."""
        return self._refresh_series

    def counts(self) -> Dict[str, int]:
        return dict(self._plan.counts())

    def auto_rows(self) -> List[Tuple[str, str, int, Optional[str]]]:
        """``(key, title, progress, host)`` of every row that creates a
        series with auto-download on, in plan order."""
        found = []
        for row in self._plan.rows:
            if row.creates and row.auto_download:
                host = self._engine._source_host(row.source_url or "")
                found.append((row.key, row.new_title or "", row.progress, host))
        return found

    def changes(self) -> Dict[str, int]:
        """How the rows differ now from the plan as it was made: rows
        ``selected`` and ``unselected`` by the user, ``renamed``,
        ``linked`` and ``follow`` (each: differs from the made value);
        ``sources`` and ``auto_download``: rows that create a series and
        have a source, or auto-download on. Memory only."""
        found = dict.fromkeys(
            ("selected", "unselected", "renamed", "linked", "follow", "sources",
             "auto_download"), 0)
        for row in self._plan.rows:
            select, title, link_to, follow = self._made[row.key]
            if row.select != select:
                found["selected" if row.select else "unselected"] += 1
            found["renamed"] += int(row.title != title)
            found["linked"] += int(row.link_to != link_to)
            found["follow"] += int(row.follow != follow)
            if row.creates:
                found["sources"] += int(row.source_url is not None)
                found["auto_download"] += int(bool(row.auto_download))
        return found

    def check(self) -> Optional[Issue]:
        """The first rule over the whole plan it breaks now, or None."""
        issue = self._plan.problem()
        return Issue(issue.code, issue.key) if issue is not None else None

    # ── Edits (Qt thread) ──────────────────────────────────────────────

    def set_selected(self, key: str, on: bool) -> EditResult:
        """Select or unselect one row. Unselecting switches its
        auto-download off; selecting never switches it on."""
        return self._edit(key, lambda row: {"select": on}, off=not on)

    def set_title(self, key: str, text: str) -> EditResult:
        return self._edit(key, lambda row: {"title": text})

    def set_link(self, key: str, title: Optional[str]) -> EditResult:
        """Link the row to one of its candidates, or to none. A row that
        links has no source and no auto-download."""

        def fields(row: Any) -> Dict[str, Any]:
            if title is None:
                return {"link_to": None}
            return {"link_to": title, "source_url": None}

        return self._edit(key, fields, off=title is not None)

    def set_follow(self, key: str, provider: str) -> EditResult:
        """Follow ``provider``'s status. Auto-download goes off when the
        row would no longer be "reading" there."""
        engine = self._engine

        def fields(row: Any) -> Dict[str, Any]:
            return {"follow": provider}

        def off(row: Any) -> bool:
            if provider not in row.remote:
                return False
            trial = replace(row, follow=provider)
            return trial.dropped or trial.status != engine.READING

        return self._edit(key, fields, off=off)

    def set_source(self, key: str, url: Optional[str]) -> EditResult:
        """Set or remove the row's source. Removing it switches
        auto-download off."""
        return self._edit(key, lambda row: {"source_url": url}, off=url is None)

    def set_auto_download(self, key: str, on: bool) -> EditResult:
        """The one way auto-download is switched on: for this row only."""
        return self._edit(key, lambda row: {"auto_download": on})

    def select_many(self, keys: Iterable[str], on: bool) -> EditResult:
        """Select or unselect several rows. Rows the rules refuse are left
        as they are and counted (``refused``). Changes only ``select``,
        and auto-download off on the rows it unselects. A rule over the
        whole plan broken afterwards undoes the whole call."""
        with self._lock:
            if self._frozen:
                return EditResult(False, BUSY)
            plan = self._plan
            PlanError = self._engine.PlanError
            done: List[Tuple[str, Dict[str, Any]]] = []
            refused = 0
            auto_off = False
            for key in keys:
                try:
                    row = plan.row(key)
                except PlanError:
                    refused += 1
                    continue
                if row.select == on:
                    continue
                old = {"select": row.select, "auto_download": row.auto_download}
                change: Dict[str, Any] = {"select": on}
                if not on and row.auto_download:
                    change["auto_download"] = False
                try:
                    plan.change(key, **change)
                except PlanError:
                    refused += 1
                    continue
                done.append((key, old))
                auto_off = auto_off or "auto_download" in change
            issue = plan.problem() if done else None
            if issue is not None:
                for key, old in reversed(done):
                    plan.change(key, **old)
                return EditResult(False, issue.code, issue.key, refused=refused)
            if done:
                self.edited = True
            return EditResult(
                True,
                auto_off=auto_off,
                changed=tuple(key for key, _old in done),
                refused=refused,
            )

    def unselect_all(self) -> EditResult:
        return self.select_many(self._keys, False)

    def _edit(self, key: str, fields: Any, *, off: Any = False) -> EditResult:
        with self._lock:
            if self._frozen:
                return EditResult(False, BUSY, key)
            plan = self._plan
            PlanError = self._engine.PlanError
            try:
                row = plan.row(key)
            except PlanError:
                return EditResult(False, NO_ROW, key)
            change = dict(fields(row))
            switch_off = off(row) if callable(off) else off
            # The session's own switch beside another edit: reported as
            # auto_off. The user's own untick (set_auto_download) is not.
            forced = bool(switch_off and row.auto_download)
            if forced:
                change["auto_download"] = False
            old = {name: getattr(row, name) for name in change}
            try:
                plan.change(key, **change)
            except PlanError as e:
                return EditResult(False, e.code or NO_ROW, e.key or key)
            issue = plan.problem()
            if issue is not None:
                plan.change(key, **old)
                return EditResult(False, issue.code, issue.key)
            changed = any(getattr(row, name) != value for name, value in old.items())
            if changed:
                self.edited = True
            return EditResult(
                True,
                key=key,
                auto_off=forced and not row.auto_download,
                changed=(key,) if changed else (),
            )

    # ── Tracker thread only ────────────────────────────────────────────

    def freeze(self) -> None:
        with self._lock:
            self._frozen = True

    def thaw(self) -> None:
        with self._lock:
            self._frozen = False

    @property
    def frozen(self) -> bool:
        return self._frozen

    def apply(self, config: Any, state: Any, now: Any) -> Any:
        """``apply_plan`` of this plan, and nothing else. Returns the
        engine's ImportResult; raises what it raises."""
        from ..trackers.importer import apply_plan

        return apply_plan(self._plan, config, state, now)

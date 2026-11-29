"""The Trackers block of a series' Detail page: AniList and MyAnimeList,
always both, as MeManga stored them.

Every widget is made in the constructor with the block as its parent,
before it gets a text or a visibility; ``refresh`` only sets texts and
shows or hides. The buttons call the page's handler with an action
(``link``, ``open``, ``unlink``) and a provider; they hold no widget of
the page. Nothing here asks a tracker for anything.
"""

from typing import Callable, Dict, Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import theme as T
from .. import tracker_texts as TT
from .wrapping_label import WrappingLabel

ACTIONS = (("link", TT.LINK_LABEL), ("open", TT.OPEN_LABEL), ("unlink", TT.UNLINK_LABEL))


def _label(parent: QWidget, *, hint: bool = False) -> WrappingLabel:
    """An empty plain-text label that already has its parent."""
    label = WrappingLabel("", parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if hint:
        label.setProperty("role", "hint")
    return label


def _show_text(label: QLabel, text: str) -> None:
    label.setText(text)
    label.setAccessibleName(text)
    label.setVisible(bool(text))


class _PairRow:
    """The widgets of one tracker's row, held for the block's life."""

    __slots__ = ("provider", "line", "state", "buttons")

    def __init__(self, provider: str, line: QLabel, state: QLabel,
                 buttons: Dict[str, QPushButton]):
        self.provider = provider
        self.line = line
        self.state = state
        self.buttons = buttons


class TrackerBlock(QFrame):
    """``on_action(action, provider)`` is the page's handler."""

    def __init__(self, parent: QWidget, on_action: Callable[[str, str], None]):
        super().__init__(parent)
        self.setProperty("role", "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)
        self.heading = QLabel(self)
        self.heading.setProperty("role", "card_title")
        layout.addWidget(self.heading)
        self.rows: Dict[str, _PairRow] = {}
        for provider in TT.PROVIDERS:
            line = _label(self)
            state = _label(self, hint=True)
            buttons: Dict[str, QPushButton] = {}
            button_row = QHBoxLayout()
            button_row.setContentsMargins(0, 0, 0, 0)
            button_row.setSpacing(T.PAD_SM)
            for action, _text in ACTIONS:
                button = QPushButton(self)
                button.setProperty("size", "sm")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(
                    lambda _checked=False, a=action, p=provider: on_action(a, p))
                button_row.addWidget(button)
                buttons[action] = button
            button_row.addStretch(1)
            layout.addWidget(line)
            layout.addWidget(state)
            layout.addLayout(button_row)
            self.rows[provider] = _PairRow(provider, line, state, buttons)
        self.hint = _label(self, hint=True)
        layout.addWidget(self.hint)
        # Texts only now that every widget has its parent.
        self.heading.setText(TT.BLOCK_HEADING)
        self.heading.setAccessibleName(TT.BLOCK_HEADING)
        for row in self.rows.values():
            for action, text in ACTIONS:
                row.buttons[action].setText(text)

    def refresh(self, title: str, views: Iterable) -> None:
        """Show ``views`` (one ``tracker_detail.PairView`` per tracker) for
        the series ``title``."""
        any_linked = False
        for view in views:
            row = self.rows[view.provider]
            _show_text(row.line, TT.pair_line(view))
            _show_text(row.state, TT.pair_state(view) if view.linked else "")
            link, open_, unlink = (row.buttons[a] for a, _t in ACTIONS)
            link.setAccessibleName(TT.link_name(view.provider))
            link.setAccessibleDescription(TT.link_description(title, view.provider))
            open_.setAccessibleName(TT.open_name(view.provider))
            open_.setAccessibleDescription(
                TT.open_description(title, view.provider, view.url) if view.url else "")
            open_.setToolTip(view.url or "")
            unlink.setAccessibleName(TT.unlink_name(view.provider))
            unlink.setAccessibleDescription(TT.unlink_description(title, view.provider))
            link.setVisible(not view.linked)
            open_.setVisible(view.linked and view.url is not None)
            unlink.setVisible(view.linked)
            any_linked = any_linked or view.linked
        _show_text(self.hint, TT.SYNC_HINT if any_linked else "")

    def button(self, provider: str, action: str) -> QPushButton:
        return self.rows[provider].buttons[action]

    def first_shown(self, provider: str) -> QPushButton:
        """The row's first button that is not hidden."""
        buttons = self.rows[provider].buttons
        for action, _text in ACTIONS:
            if not buttons[action].isHidden():
                return buttons[action]
        return buttons["link"]

# Qt Quick interface: test coverage against the widget tests

Each slice of the Qt Quick interface records here which widget tests its
tests replace. The widget tests stay until the widget interface is removed.

## S00

Foundations (theme tokens, fonts, window shell, launcher switch). No widget
test is replaced by this slice.

## S01

Text, card and shadow primitives. No widget test is replaced.
`test_strings.py` pins the status labels and order to the widget
interface's (`memanga.gui.theme.tokens`).

## S02

Icons, icon button, status dot and badge. The widget icon tests
(`tests/unit/gui/test_app_icon.py` covers the application icon and stays)
have no counterpart to replace; nothing is retired.

## S03

Buttons, focus ring, tooltips, toasts and dialogs.

| Widget test | Qt Quick counterpart |
|---|---|
| `components/test_toast.py`: unknown kind, plain text and accessible name | `test_toasts.py::test_unknown_kind_is_info`, `test_toast_host.py::test_toast_shows_text_bottom_centre` (the Label is plain text) |
| `components/test_toast.py`: long message wraps inside the parent, follows the parent width | `test_toast_host.py::test_long_text_wraps_inside_the_window` |
| `components/test_toast.py`: toasts do not overlap, dismissing closes the gap | `test_toasts.py` queue tests (one toast at a time: `test_second_toast_waits_then_shows_on_expire`, `test_waiting_list_is_bounded_and_keeps_errors`) |
| `components/test_toast.py`: colours follow the theme | theme binding of `Toast.pal`; colour tokens are covered by `test_buttons.py` and the S00 theme tests |
| `components/test_error_details.py`: summaries, `has_more_detail`, incomplete notice | `test_errors.py` (including a same-result check against the widget module) |

Not ported here: the error details dialog and its tooltip (a later slice), and
`notify_error` (needs the state store). The widget test files stay until the
widget interface is removed.

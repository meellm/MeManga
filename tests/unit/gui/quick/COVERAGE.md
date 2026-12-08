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

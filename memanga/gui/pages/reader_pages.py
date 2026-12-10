"""The reader's page files moved to ``memanga.gui.quick.reader.page_files``.
Until the widget interface is removed this name is that same module, so
what the widget reader imports or patches here is the moved module's."""

import sys

from ..quick.reader import page_files as _moved

sys.modules[__name__] = _moved

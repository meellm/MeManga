"""``--config-dir`` for the desktop app's own starts.

Shared by the module entry and the packaged app (``gui/__main__.py``) and
by the ``memanga-gui`` script (:func:`memanga.gui.main`). Nothing here
runs on import: importing ``gui/__main__.py`` instead would start its
logging and log "Running from source".
"""

import os
import sys
from pathlib import Path

CONFIG_DIR_FLAG = "--config-dir"
CONFIG_DIR_ERROR = "--config-dir needs a directory"


def take_config_dir(argv: list, environ) -> str | None:
    """Apply ``--config-dir DIR`` / ``--config-dir=DIR`` from ``argv``.

    The last one wins, and it wins over an existing
    ``$MEMANGA_CONFIG_DIR`` (the command line's rule, issue #221). The
    flags and their values leave ``argv`` (Qt never sees them) and the
    absolute folder goes into ``environ["MEMANGA_CONFIG_DIR"]``: the
    config folder, the logs, the self-tests and child processes all
    follow that variable.

    Returns an error text, with ``argv`` and ``environ`` untouched, when a
    flag has no directory: given last, empty, or, in the separated form,
    followed by anything starting with ``-`` (an option such as
    ``-platform``, or a lone ``-``). None otherwise (no flag is no
    change). A folder whose name starts with a dash is named with the
    equals form (``--config-dir=-odd``) or a path (``--config-dir ./-odd``).
    """
    kept = argv[:1]
    chosen = None
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg == CONFIG_DIR_FLAG:
            value = argv[index + 1] if index + 1 < len(argv) else ""
            if not value or value.startswith("-"):
                return CONFIG_DIR_ERROR
            chosen = value
            index += 2
            continue
        if arg.startswith(CONFIG_DIR_FLAG + "="):
            value = arg[len(CONFIG_DIR_FLAG) + 1:]
            if not value:
                return CONFIG_DIR_ERROR
            chosen = value
        else:
            kept.append(arg)
        index += 1
    if chosen is None:
        return None
    argv[:] = kept
    environ["MEMANGA_CONFIG_DIR"] = str(Path(chosen).expanduser().absolute())
    return None


def apply_config_dir_flag() -> None:
    """The first step of the start-up, before anything opens a file in
    the config folder (the windowed build's stream repair opens
    runtime.log there). A flag without a directory ends the start with
    exit code 2: never the default library instead of the one named. The
    error goes to stderr when there is one (not in the windowed build,
    whose streams are not repaired yet)."""
    problem = take_config_dir(sys.argv, os.environ)
    if problem is None:
        return
    try:
        sys.stderr.write(f"error: {problem}\n")
        sys.stderr.flush()
    except (AttributeError, OSError, ValueError):
        pass
    sys.exit(2)

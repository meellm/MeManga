"""List trackers (AniList, MyAnimeList): shared model and rules.

``model`` holds provider ids, errors, remote entries, series links and
the checks for tracker settings; ``mapping`` holds the status and
chapter-progress rules. Both use only the standard library and the
chapter model, so the CLI, the desktop app and the state stores share
them without loading anything else.
"""

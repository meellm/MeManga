# Qt Quick interface: test coverage against the widget tests

The earlier widget interface and its tests were removed in S63. Each slice
of the Qt Quick interface recorded here which widget tests its tests
replaced: the tables show which test replaced which, or why a widget test
was retired. A widget test's path is relative to `tests/unit/gui/` as it
was; those files are gone. The live record is `parity_rows.py`: every
interface feature and its tests, checked by `test_parity_rows.py`.

## S00

Foundations (theme tokens, fonts, window shell, launcher switch). No widget
test is replaced by this slice.

## S01

Text, card and shadow primitives. No widget test is replaced.
`test_strings.py` pins the status labels and order to the widget
interface's values.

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
| `components/test_error_details.py`: summaries, `has_more_detail`, incomplete notice | `test_errors.py` (including the widget module's results, kept as values) |

Not ported here: the error details dialog and its tooltip (a later slice), and
`notify_error` (needs the state store).

## S03b

Toggle, check box, radio mark, segmented control, chip, progress bar
(`tests/qml/test_selection_controls.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `components/test_components.py`: check box updates its text and result | `test_checkbox_toggles_by_click_and_keys`, `test_checkbox_indicator_and_label` |
| `test_keyboard_navigation.py`: keyboard focus marks visible, pointer focus hidden | `test_segmented_focus_follows_the_selection`, the S03 focus ring tests |
| `components/test_progress_item.py`: the bar part (shown, cleared) | `test_progress_fill_width_follows_value`, `test_progress_second_segment_follows_the_first_and_never_overflows` |

The download row itself (states, wording) is a later slice.

## S03c

Text and number fields, slider, scroll bar, menu, page scroller
(`tests/qml/test_input_controls.py`, `test_menu.py`, `test_page_scroller.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `components/test_components.py::TestJumpSlider`, `TestJumpSliderPointer`: a press jumps to the pressed position | `test_slider_press_on_the_track_jumps_there`, `test_slider_arrow_keys_step` |
| `test_keyboard_navigation.py`: scroll areas are not first focusable, scrolled-out controls | `test_scroller_is_not_a_tab_stop`, `test_scroll_bar_is_never_a_tab_stop`, `test_tab_focus_scrolls_the_control_into_view` |
| `test_keyboard_navigation.py`: keyboard focus marks visible | `test_text_field_ring_shows_for_any_focus_reason` (fields show the ring for every focus) |

## S04

Navigation state, title bar tabs, page host, global shortcuts
(`tests/unit/gui/quick/test_nav.py`, `tests/qml/test_navigation.py`, `test_title_bar.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| sidebar active item (`test_keyboard_navigation.py::test_sidebar_navigation_keeps_focus_in_sidebar`) | `test_focus_stays_on_the_tab_after_a_tab_click`, `test_library_tab_is_selected_at_start` |
| Detail keeps Library active | `test_open_detail_keeps_the_library_tab`, `test_detail_keeps_the_library_tab_selected` |
| focus hand-over, issue #396 (`test_quick_second_page_change_still_gets_focus`, `test_card_opened_from_keyboard_takes_focus_to_detail`, `test_card_opened_with_the_mouse_gets_focus_but_no_ring`, `test_back_from_detail_lands_on_library_not_sidebar`) | `test_focus_follows_into_the_new_page_when_it_was_in_the_old_one`, `test_two_quick_changes_hand_focus_to_the_last_page`, `test_pointer_driven_change_gives_no_ring` |
| page keys from outside the scroll area (`test_page_down_scrolls_from_a_control_outside_the_scroll_area`) | `test_page_keys_on_the_title_bar_scroll_the_page` |
| global shortcuts (`TestShortcuts`: Ctrl+K, Ctrl+, , back on detail) | `test_shortcuts_change_pages`, `test_back_shortcut_only_where_back_exists`, `test_shortcuts_are_off_while_a_dialog_is_open` |

Card, reader and zoom shortcuts come with their pages.

## S05

Composition root: event pump, background tasks, notifier, start and end of a
run (`test_controller.py`, `test_tasks.py`, `test_notifier.py`,
`test_launch_backend.py`, `test_runtime.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `test_app_state_flush.py`: the state is written once more on close | `test_controller.py::test_shutdown_saves_the_state`, `test_shutdown_skips_the_save_when_the_state_did_not_load` |
| `test_app_error_notifications.py`: short message, full error kept as details | `test_notifier.py::test_error_shortens_the_message_and_keeps_the_details` (the per-handler cases come with S06b) |

Added without a widget counterpart: the pump (`tick`, cap, `drain`, a poll
that raises), the shutdown order, the bounded wait for owned work, a failing
step, `Tasks` and `TaskScope` (delivery on the GUI thread, cancel, reset,
stopped worker), and the launcher's wiring.

Left for later: the close questions and the close with running downloads
(`test_app_close_downloads.py`) need the window and come with S44.

## S06

Download batches and new-chapter badges (`test_batches.py`,
`test_new_chapters.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `test_app_download_batches.py`: all 16 tests | `test_batches.py`, same names and assertions |
| `pages/test_pages.py::TestDownloadsQueueing::test_manual_badge_unchanged_after_download_error`, `..._after_download_cancelled`, `test_auto_batch_cancelled_uses_task_id_title_fallback` | `test_new_chapters.py`, same names |

Added without a widget counterpart: the summary toast kinds, silence while
closing, delivery through the event bus, the count of chapters saved while
closing, the badge rules of each `NewChapters` method and the "I'm on chapter
N" threshold.

Ported in S19 (`test_admission.py`, same names): the `TestDownloadsQueueing`
badge tests that go through the page's check handling (`test_auto_badge_clears_after_batch_finishes`,
`test_auto_badge_keeps_failed_batch_count`,
`test_auto_badge_accounts_for_skipped_downloaded_chapters`,
`test_overlapping_duplicate_check_waits_for_original_terminal_event`,
`test_immediate_terminal_event_settles_pre_registered_task`,
`test_unrelated_same_title_completion_does_not_consume_batch` and the
redownload tests).

## S06b

Event handlers and tracker timers (`test_controller_events.py`,
`test_controller_trackers.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `test_app_error_notifications.py`: `TestCheckError`, `TestDownloadError`, `TestKindleError` | `test_controller_events.py`, same names (the log is now on `memanga.gui.quick`) |
| `test_app_error_notifications.py::TestKindleError::test_subscribed` | `test_controller_events.py::test_subscriptions` (every event the controller handles) |
| `test_app_kindle_notifications.py`: all tests | `test_controller_events.py`, same names |
| `test_app_trackers.py::test_start_back_online_and_a_check_each_ask_for_one_drain` | same name, timers called directly instead of waited for |
| `test_app_trackers.py::test_closing_returns_within_the_grace_with_the_state_saved` | same name, `controller.shutdown()` in place of closing the window |
| `test_app_trackers.py::test_a_check_turns_read_elsewhere_progress_into_chapter_marks_once` | same name |

Not ported: `test_app_trackers.py::test_drains_are_recorded_per_service`
tests that file's own fixture and stays where it is.

Added without a widget counterpart: source holds and resumes, a check while
closing, correlated, failed or `queue_all` checks, the chapter cache keys, the
threshold saved to disk, the network coming back (toast, drain, signal), the
retry timer, tracker notices and toast, account changes, drain slots while
closing or failing, and the timers stopped before the tracker service.

## S06c

Periodic save and source defaults (`test_controller_flush.py`,
`test_source_defaults.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `test_app_source_recuration.py`: `TestRecurateFixedSources`, `TestFreshInstallUnaffected` (all tests) | `test_source_defaults.py`, same names and assertions |
| `test_app_state_flush.py::TestPeriodicSave::test_a_tick_writes_on_the_background_thread` | `test_controller_flush.py`, same name |
| `test_app_state_flush.py::TestPeriodicSave::test_a_tick_after_a_reload_saves_the_new_state` | `test_a_tick_saves_the_current_state_object` (the state object replaced directly; the reload half comes with S39) |

Added without a widget counterpart: the constants keep the widget
interface's values, the launcher repairs before it seeds and both
run before the event bus exists, the save timer's interval, the timer stopped
before the final save, and a failing tick.

Left for later: `test_app_state_flush.py::TestReload` (S39), the `TestClose*`
classes and `TestRemoveAfterReadAtClose` (S44).

## S07

Automatic checks and the window frame's view model (`test_auto_check.py`,
`test_shell_vm.py`).

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `MeMangaApp._auto_check` 3 s after start and 800 ms after the network returns (no widget test) | `test_auto_check.py` items 1-8, `test_network_recovery_through_the_controller_arms_the_check` |
| `components/test_components.py::TestSidebar::test_set_count_zero_clears_badge_text` | `test_shell_vm.py::test_badge_text` (0 gives no badge) |
| `test_accessibility_names.py::TestSidebar::test_badge_count_is_described` | `test_shell_vm.py::test_unread_and_bell_label_follow_notifications` |
| `test_accessibility_names.py::test_sync_progress_is_named`, `test_qt_fixtures.py::test_the_sync_bar_resets_after_its_delay_and_never_on_a_deleted_window` | the progress bar is replaced by the status text: `test_shell_vm.py::test_status_texts`, `test_status_follows_the_automatic_check` |
| `test_network_status.py::TestOfflineBanner::test_shows_on_offline_event`, `test_hides_on_online_event` | `test_shell_vm.py::test_offline_follows_the_bus` |

Additions: the check repeats at the time the status line names (the widget
interface checked only at start and after the network returned), a failed
check retries after five minutes, a 30 s tick catches a check missed while
the system slept, and "Check now" on the status line.

Not carried, by decision: the widget's "Checking…" toast and the Library and
Sources counts in the side bar.

### S07 window (`tests/qml/test_shell_status.py`)

| Widget test | Qt Quick counterpart |
|---|---|
| `test_network_status.py::TestOfflineBanner::test_starts_hidden`, `test_shows_on_offline_event`, `test_hides_on_online_event` | `test_offline_strip` |
| `test_network_status.py::TestOfflineBanner::test_suppressed_hides_and_release_shows_the_current_state`, `pages/test_reader_fullscreen.py::test_hidden_in_fullscreen_and_back_as_the_network_is` | `test_offline_strip_is_hidden_on_the_reader` (the strip is off on the reader page; fullscreen comes with the reader) |
| `components/test_components.py::TestSidebar::test_set_count_zero_clears_badge_text` (the visible badge) | `test_downloads_badge_and_its_name` |
| `test_accessibility_names.py::TestSidebar::test_badge_count_is_described` (the bell) | `test_bell_dot_only_with_unread` |

Not carried, by decision: `TestOfflineBanner::test_retry_button_invokes_callback`
(the strip has no button; clicking the status line asks for a new probe).
Additions: the status line as a button (click, F5, Ctrl+R), the bell dot,
the tab order tabs, status, bell, Add manga
(`test_tab_order_is_tabs_status_bell_add`, moved here from
`test_title_bar.py` with the status stop added).

## S08

Covers: the cache's access by key, the cover service (fetch, MangaDex
repair, backfill) and the cover image maths (`test_cover_cache_api.py`,
`test_covers.py`, `test_cover_maths.py`).

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `test_app_cover_fallback.py::TestCoverLoadFailedFallback::test_dead_library_url_replaced` | `test_covers.py::TestCoverLoadFailedFallback::test_dead_library_url_replaced` |
| `test_app_cover_fallback.py::TestCoverLoadFailedFallback::test_attempted_once_per_url` | `test_covers.py::TestCoverLoadFailedFallback::test_attempted_once_per_url` |
| `test_app_cover_fallback.py::TestCoverLoadFailedFallback::test_url_not_in_library_is_noop` | `test_covers.py::TestCoverLoadFailedFallback::test_url_not_in_library_is_noop` |
| `test_app_cover_fallback.py::TestCoverLoadFailedFallback::test_success_and_offline_events_ignored` | `test_covers.py::TestCoverLoadFailedFallback::test_success_and_offline_events_ignored` |
| `MeMangaApp._backfill_missing_covers` 5 s after start and 0.5 s after the network returns (no widget test) | `test_backfill_looks_up_titles_without_a_cover`, `test_backfill_does_nothing_when_blocked`, `test_start_arms_the_backfill_and_recovery_arms_it_sooner`, `test_network_recovery_through_the_controller_arms_the_backfill` |
| `MeMangaApp._on_cover_fetch_request` (no widget test) | `test_fetch_requests_reach_the_worker` |
| `pages/test_library_improvements.py::TestCovers::test_cover_arrives_without_rebuilding_the_grid`, `test_failed_cover_changes_nothing` (the service side) | `test_an_arrived_cover_is_ready_and_bumps_once`, `test_a_failed_cover_is_not_ready` |

Cache additions (`key_for`, `path_for_key`, `has`, `request`):
`test_cover_cache_api.py`. `get_cover` now calls `request`; the tests of
`test_cache.py` are unchanged.

Not carried, by decision D26: the widget placeholder (`test_cache.py`
`TestPlaceholder`, `TestPlaceholderIdentity`,
`pages/test_library_improvements.py::TestPlaceholderPalette` and
`TestCovers::test_missing_cover_shows_the_cards_own_placeholder`). The new
interface draws the striped placeholder (`test_cover_maths.py`).

### S08 window (`tests/qml/test_cover.py`)

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_library_improvements.py::TestCovers::test_cover_arrives_without_rebuilding_the_grid` (the image) | `test_a_cached_cover_is_shown_with_round_corners` |
| `pages/test_library_improvements.py::TestCovers::test_failed_cover_changes_nothing` (the image) | `test_an_unknown_key_keeps_the_placeholder` |
| `test_cache.py::TestGetCover::test_loads_valid_image_from_disk` (scaled and cropped to the box) | `test_cover_maths.py::test_read_scaled_gives_the_exact_pixel_box`, `test_fitted_scales_crops_and_rounds` |

Since the M2 polish (S10 note, section 0.2) the images are rendered to
files by `Covers` on worker threads instead of an image provider:
`test_covers.py` covers the renders (file URLs, pending and failed ids,
the coalesced bump, the per-run folder, covers that arrive, the file
limit) and `test_cover_maths.py` the `render` and `band_color` helpers;
`test_cover.py` runs on the real service with inline renders.

`TestCovers::test_list_rows_and_the_rail_take_the_cover_too` comes with the
pages that show covers (S09 on). Additions: the striped placeholder and its
theme (`test_placeholder_loads_from_a_file_with_bands_and_round_corners`,
`test_the_theme_changes_tint_and_placeholder`), the image ids, the cover shadow
and the accessible name.

## S09

Covers: the list model base, the shelf's rows and the Library view model
(`test_role_list_model.py`, `test_library_model.py`, `test_library_vm.py`).

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_library_improvements.py::TestStatusSet::test_status_sort_follows_the_status_order` | `test_library_model.py::test_status_sort_follows_the_status_order` |
| `pages/test_library_improvements.py::TestStatusSet::test_dropped_manga_can_be_filtered` | `test_library_model.py::test_dropped_manga_can_be_filtered`, `test_library_vm.py::test_status_filter_applies_at_once` |
| `pages/test_library_improvements.py::TestStatusSet::test_a_chip_for_every_status` (keys and labels) | `test_library_vm.py::test_first_refresh_fills_the_model_by_title_and_counts_the_chips` |
| `pages/test_library_improvements.py::TestEmptyStates::test_filter_without_matches_says_so` (the state) | `test_library_vm.py::test_no_matches_then_clear_filters` |
| `pages/test_library_improvements.py::TestEmptyStates::test_status_chip_without_matches_says_so` (the state) | `test_library_vm.py::test_no_matches_then_clear_filters`, `test_library_model.py::test_status_filter_without_matches_is_empty` |
| `pages/test_library_improvements.py::TestEmptyStates::test_new_library_says_how_to_start_and_where_downloads_go` (the state) | `test_library_vm.py::test_an_empty_library_is_empty_not_no_matches` |
| `pages/test_pages.py::TestLibraryPage::test_search_is_debounced` | `test_library_vm.py::test_query_waits_for_the_filter_timer`, `test_typing_again_restarts_the_filter_timer` |
| `pages/test_pages.py::TestLibraryPage::test_check_done_coalesces_bursts` | `test_library_vm.py::test_each_event_schedules_one_refresh` |
| `LibraryPage._get_filtered_manga` sort keys `title`, `last_updated`, `recently_added`, `chapter_count` (no widget test) | `test_library_model.py::test_sort_by_title_ignores_case`, `test_state_sort_keys` |
| `components/test_components.py::TestMangaCard::test_sub_text_shows_read_when_total_known` | `test_library_model.py::test_build_row_fills_every_role` (progress line and name "read 3 of 12 chapters") |
| `components/test_components.py::TestMangaCard::test_sub_text_appends_new_count` | `test_library_model.py::test_badge_text`, `test_build_row_fills_every_role` (badge and name "2 new") |

Changed by decision (design S09): the sub-line reads "Status · Ch. N"
or "Status · N chapters" instead of "Read X/N +K"; the read count is on
the progress line and in the accessible name, the new count on the badge.
The widget page's stats line (LB09) is not carried: the "All" chip
carries the total.

Additions: the role model's in-place updates against resets, the "On hold"
filter matching the older "paused" spelling, an unknown sort key sorting by
title, refreshing only while the page is shown, and the correlated check
that schedules nothing.

Left for later slices: the Continue Reading rail and the first-launch
screen (`TestContinueReading`, the empty-state text with the download
folder) in S10; the sort control, the list view and the context menu
(`TestStatusSet::test_menu_offers_every_status`) in S11.

### S09 window (`tests/qml/test_library_shelf.py`)

| Widget test | Qt Quick counterpart |
|---|---|
| `test_accessibility_names.py::TestCards::test_manga_card_named_by_title_with_painted_state` | `test_accessible_names` (title, status, "read 3 of 12 chapters", "2 new"; the description "Opens the series") |
| `test_keyboard_navigation.py::TestCardsAnswerKeys::test_manga_card` (Return, Space) | `test_cards_open_the_detail_page` (click, Return, Space, Enter) |
| `pages/test_library_improvements.py::TestStatusSet::test_a_chip_for_every_status` (the chips shown) | `test_chips_filter_the_grid` |
| `pages/test_library_improvements.py::TestStatusSet::test_dropped_manga_can_be_filtered` (the grid) | `test_chips_filter_the_grid` |
| `pages/test_library_improvements.py::TestEmptyStates::test_filter_without_matches_says_so` | `test_filter_field_no_matches_and_clear` |
| `pages/test_library_improvements.py::TestEmptyStates::test_new_library_says_how_to_start_and_where_downloads_go` (an interim text in S09) | replaced in S10 by `test_library_home.py::test_first_launch` |
| `pages/test_library_improvements.py::TestCovers::test_list_rows_and_the_rail_take_the_cover_too` (grid cards) | `test_card_layout` (the card's `Cover`); list rows and the rail are S11 and S10 |

The menu keys of `TestCardsAnswerKeys::test_manga_card` (Shift+F10, Menu)
come with the context menu in S11. Additions: the grid maths at two
widths, the badge and progress line placement, arrow keys between cards,
the hover lift, lazy card content, the header's wrapping, Ctrl+F, and the
flat chip (`test_selection_controls.py`). `test_navigation.py` now finds
the library's first chip where it found the placeholder's page scroller.

## S10

Covers: the hero card, the new-chapters card and the first-launch screen
(`test_library_home.py`), and the view model's actions on them.

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_library_improvements.py::TestContinueReading::test_hidden_for_manga_never_opened_in_the_reader` | `test_library_home.py::test_a_downloaded_chapter_is_not_a_reading_position` |
| `pages/test_library_improvements.py::TestContinueReading::test_shows_the_chapter_last_opened_with_real_progress` | `test_hero_is_the_series_read_last`, `test_hero_line_without_a_page_position_uses_the_read_chapters` |
| `pages/test_library_improvements.py::TestContinueReading::test_unknown_total_shows_an_empty_bar` | `test_hero_progress_with_an_unknown_total_is_empty` |
| `pages/test_library_improvements.py::TestContinueReading::test_completed_and_dropped_are_left_out` | `test_hero_skips_finished_series` |
| `pages/test_library_improvements.py::TestContinueReading::test_opens_the_reader_when_the_chapter_is_on_disk` | `test_resume_target`, `test_resume_opens_the_reader_or_the_series` |
| `pages/test_pages.py::TestLibraryPage::test_continue_rail_hidden_when_nothing_to_continue` | `test_without_a_reading_position_the_series_added_last` ("Just added" instead of no card), `test_empty_library_has_no_hero` |
| `pages/test_library_improvements.py::TestEmptyStates::test_new_library_says_how_to_start_and_where_downloads_go` (the state and the folder sentence) | `test_first_launch_facts`, `test_view_model_values_follow_a_refresh` |
| `test_keyboard_navigation.py::TestCardsAnswerKeys::test_continue_card` | `tests/qml/test_library_home.py::test_tab_order` (the hero's buttons and cover are tab stops; Return and Space are the buttons') |
| `pages/test_library_improvements.py::TestCovers::test_list_rows_and_the_rail_take_the_cover_too` (the rail) | `tests/qml/test_library_home.py::test_hero_layout` (`heroCover`), `test_new_chapters_card` (`newRowCover`) |
| Library "Check now" link (status line, no widget test) | `tests/qml/test_library_home.py::test_caught_up` |

Changed by decision (design S10): the continue rail becomes one hero card
(the series read last; without one, the series added last as "Just
added"); the new-chapters card lists counts ("N new chapters"), not
chapter ranges; an empty library shows the first-launch screen, whose
last line names the download folder.

Interim limits: "Get" and "Download all N" make today's download request
(`check_updates(..., force=True, queue_all=True)`) and open Downloads;
queueing what it finds is done by the downloads slice (S19). "Paste a
link" opens the add dialog of S20 (`addRequested`) and "Import…" opens
Settings → Trackers until S37. "Resume reading" opens a placeholder reader
page until the reader slices.

### S10 window (`tests/qml/test_library_home.py`)

Hero and new-chapters metrics at 1100 and 900 wide, the hero's buttons
(reader placeholder, series page), "Get" and "Download all" (the fake
worker's calls and Downloads), the caught-up state and "Check now" (the
fake automatic check), the first-launch screen (texts, column, three equal
cards, the first with the card shadow, the add signal and Settings), its
cards at 900 and at 600 wide, the tab order and the focus following into
the page. `test_buttons.py` adds the PillButton overrides (fill, paddings,
size and weight, the hover variant, the trailing icon).
`test_navigation.py` now expects the first-launch screen in the empty
library of the shared services, and the reader's placeholder page.

## S11

Covers: the sort, the view mode and the card menu's actions
(`test_library_vm.py`), the new row roles (`test_library_model.py`) and
the model's lookups by key (`test_role_list_model.py`).

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestLibraryPage::test_set_view_mode_persists` | `test_library_vm.py::test_set_view_mode_stores_and_leaves_the_model` |
| `LibraryPage._on_sort_change` (`gui.sort_by` stored; no widget test) | `test_library_vm.py::test_set_sort_stores_saves_and_sorts`, `test_an_unknown_sort_changes_nothing`, `test_initial_sort_from_the_config` |
| `pages/test_library_improvements.py::TestStatusSet::test_menu_offers_every_status` | `test_library_vm.py::test_set_status`, `test_an_unknown_status_is_ignored`; `tests/qml/test_library_tools.py::test_right_click_opens_the_card_menu_at_the_pointer` |
| `LibraryPage._ctx_check` (no widget test) | `test_library_vm.py::test_menu_requests[checkSeries-…]` |
| `LibraryPage._ctx_download_all` (issue #15, `from_chapter=0.0`; no widget test) | `test_library_vm.py::test_menu_requests[downloadAll-…]` |
| `LibraryPage._continue_reading` from the menu (no widget test) | `test_library_vm.py::test_continue_reading` |

Changed by decision (design S11): the sort is a pill menu of the same five
stored choices; "Last read" is not added (`gui.sort_by` is a validated
choice of five, and the hero card already answers "what was I reading":
a reduction of D06). The card menu has "Continue Ch. N" and no "Remove…"
yet (S22 adds it with its dialog). Offline, "Check for updates" and
"Download all" show the offline warning instead of queueing a check that
fails.

### S11 window (`tests/qml/test_library_tools.py`)

| Widget test | Qt Quick counterpart |
|---|---|
| `test_keyboard_navigation.py::TestCardsAnswerKeys::test_manga_card` (Shift+F10, Menu) | `test_keys_open_the_card_menu[menu]`, `[shift+f10]` (F10 alone opens nothing) |
| `test_keyboard_navigation.py::TestCardsAnswerKeys::test_manga_row` | `test_list_rows_open_and_move`, `test_list_row_space_and_menu_key` |
| `test_keyboard_navigation.py::test_focus_returns_to_card_after_quick_action` | `test_set_status_keeps_focus_on_the_card`, `test_set_status_out_of_the_filter_moves_focus_to_the_first_card`, `test_set_status_of_the_last_shown_card_moves_focus_to_the_all_chip` |
| `test_keyboard_navigation.py::TestKeyHelpers::test_context_menu_keys` | `test_keys_open_the_card_menu` |
| `test_accessibility_names.py::TestLibrary::test_filter_sort_and_view_toggles_are_named` | `test_sort_pill_and_menu` ("Sort by, Title A–Z"), `test_view_switch` ("Grid view", "List view") |
| `test_accessibility_names.py::TestLibrary::test_current_view_is_described` | `test_view_switch` ("Current view" on the selected segment) |
| `pages/test_library_improvements.py::TestCovers::test_list_rows_and_the_rail_take_the_cover_too` (list rows) | `test_list_rows` (`rowCover`) |

Changed by decision: the segment that is not selected has no description
(the widget page said "Show covers in a grid" and "Show a compact list").
`pages/test_library_improvements.py::TestListRowProgress` ("No source ·
read to N" on source-free rows): `test_list_row_without_a_source_says_so`
("No source", decided in design S12); "read to N" stays covered by the
row's "N/M read" text in `test_list_rows`.

Additions: the header's wrap with the tools (one row when everything
fits, tools and filter together on the next row otherwise), the sort menu
by pointer and keyboard (Down opens on the current choice, Escape keeps
the sort), the list row's columns and the read column below 640 px, the
menu at the pointer, the Continue row only with a reading position, and
the menu actions' calls. `test_selection_controls.py` adds the glyph
segments, `test_role_list_model.py` the lookups by key. The S09 header
tests (`test_header_on_one_row_at_1100`,
`test_header_wraps_the_filter_then_the_chips`) moved here with the tools:
`test_header_one_row_when_everything_fits`,
`test_header_moves_tools_and_filter_together`,
`test_header_at_1100_follows_the_fit_rule`.

## S12

Covers: the series page's view model (`test_detail_vm.py`), its texts and
numbers (`test_detail_facts.py`), the guarded config write
(`test_entries.py`) and the page (`tests/qml/test_detail_page.py`): the
columns, the cover and read button, the title, the status pills, the
progress card with its read bar and facts, and the way back.

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestDetailPage::test_renders_with_manga` | `tests/qml/test_detail_page.py::test_two_columns_at_1100`, `test_title_size_follows_the_window`, `test_read_button`; `test_detail_vm.py::test_activation_reads_the_key_and_announces_once` |
| `pages/test_pages.py::TestDetailPage::test_status_dropdown_persists` | `test_detail_vm.py::test_set_status`, `test_set_status_failing_save`; `tests/qml/test_detail_page.py::test_status_pills` |
| `_write_entry`'s roll-back on a failed save (mode change) | `test_entries.py::test_a_failed_save_puts_the_old_values_back`, `test_an_unknown_title_is_a_lookup_error` |
| Stats line (`DetailPage._stats_text`: downloaded, last chapter, updated; no widget test of its own) | `test_detail_facts.py::test_facts`, `test_facts_edges` |
| Back button and Alt+Left | `tests/qml/test_detail_page.py::test_back_link_and_shortcut`; `test_navigation.py::test_back_link_on_detail_returns_to_the_library` |
| The page refreshing after downloads, reads and checks of its series | `test_detail_vm.py::test_an_event_for_this_series_schedules_one_refresh`, `test_check_results_name_the_series`, `test_events_on_another_page_only_mark_it_stale` |

Changed by decision (design S12): the status is a row of pills (the
widget page had a dropdown); its save is guarded like the mode's (a
failed save changes nothing and says so). The stats line becomes three
facts; the size on disk is not shown until the chapter list (S14). A
series that disappears while shown returns to the library once
(`test_a_missing_series_returns_once`).

Interim limits: the read button opens the reader only for a downloaded
chapter (a toast says so otherwise) and the reader is still the
placeholder; no chapter list (S14-S16), Edit (S21), Remove (S22), Make
primary or Mark all read (S23) or trackers card (S36) yet.

Additions: the read bar's segments and edges, the facts' columns, the
status pills keeping their widths, the series page's initial focus on the
read button, the title size at 1100 and 900, the back link's metrics, and
the link button's icon, weight and hover tone
(`test_buttons.py::test_link_button_glyph_weight_and_hover_tone`).

## S13

Covers: the series page's sources card and option cards (new chapters,
Kindle, reader layout) with "Check now" (`test_detail_cards.py`, unit and
`tests/qml`), and the segment paddings of `Segmented`
(`test_selection_controls.py::test_segment_paddings`).

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_detail_trackers.py::test_auto_records_its_start_before_the_mode` (the start recorded before the mode; a failing state save changes nothing) | `test_detail_cards.py::test_auto_records_the_start_before_the_mode`, `test_a_failing_start_changes_nothing` |
| Mode change with a failed config save (`DetailPage._write_entry`) | `test_detail_cards.py::test_set_mode_failing_save`; `tests/qml/test_detail_cards.py::test_mode_segmented_follows_the_view_model` |
| Mode toasts and hints (`tracker_texts.mode_toast`, `mode_hint`) | `test_detail_cards.py::test_set_mode`, `test_auto_records_the_start_before_the_mode` |
| `pages/test_pages.py::TestDetailPage::test_kindle_toggle_follows_scope` | `test_detail_cards.py::test_kindle_follows_the_scope_without_a_choice`, `test_set_kindle`; `tests/qml/test_detail_cards.py::test_kindle_toggle` |
| Kindle toggle without email delivery | `test_set_kindle_without_delivery_is_ignored`; `tests/qml/test_detail_cards.py::test_kindle_without_delivery_links_to_settings` |
| Reader layout (`DetailPage._on_layout_change` and its fallback chain) | `test_detail_cards.py::test_set_layout`, `test_default_layout`; `tests/qml/test_detail_cards.py::test_layout_segmented` |
| Source and backup display (`DetailPage._get_source_display`) | `test_detail_cards.py::test_source_pair`, `test_sources_map`; `tests/qml/test_detail_cards.py::test_sources_card` |
| Check of one series from its page | `test_detail_cards.py::test_check_now_offline`, `test_check_now_on_an_auto_series`, `test_checking_ends_with_its_check`; `tests/qml/test_detail_cards.py::test_check_now` |

Changed by decision (design S13): Kindle, the reader layout and the
mode are saved through the same guarded write as the status (the widget
page saved Kindle and the layout without a guard). Without Kindle
delivery the switch is disabled and "Set up Kindle delivery" opens
Settings → Kindle. Each source shows its health ("Working", "Slow or
failing", "Failing", "Not checked yet") and the backup its takeover rule.

Interim limits: no "Change", "Add one" (S21) or "Make primary" (S23)
links on the sources card; without a backup it says "No backup source.".

Additions: the option cards' columns at 1100 and 900 with shared row
heights, the long domain elided in the sources card, "Check now" while a
check runs ("Checking…", disabled), and the page's tab order
(`tests/qml/test_detail_cards.py::test_tab_order`).

## S14

Covers: the series page's chapter list. The rows come from one state read
(`test_chapter_rows.py`); the list's view model is in `test_chapters_vm.py`;
the model's one-row update is in `test_role_list_model.py`; the list on the
page is in `tests/qml/test_chapter_list.py`.

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_detail_chapter_list.py::TestRows::test_one_row_per_chapter_newest_first` | `test_chapter_rows.py::test_filters_and_order`, `test_order_follows_the_library_rule`; `test_chapters_vm.py::test_a_long_series_shows_the_latest_twelve`; `tests/qml/test_chapter_list.py::test_collapsed_list` |
| `pages/test_detail_chapter_list.py::TestRows::test_row_state_follows_the_chapter` | `test_chapter_rows.py::test_row_kinds`, `test_marks_and_weight`, `test_undelivered_rows`; `tests/qml/test_chapter_list.py::test_row_kinds` |
| `pages/test_detail_chapter_list.py::TestRows::test_counts_in_summary_and_chips` (the counts) | `test_chapter_rows.py::test_counts_are_the_widget_numbers` |
| `pages/test_detail_chapter_list.py::TestRows::test_filter_shows_matching_rows_only` (the rules) | `test_chapter_rows.py::test_filters_and_order` |
| `pages/test_detail_chapter_list.py::TestRowUpdatedInPlace::test_finished_download_replaces_only_its_row` | `test_chapters_vm.py::test_a_finished_download_changes_only_its_row`, `test_a_cancelled_download_drops_its_live_state` |
| `pages/test_detail_chapter_list.py::TestRowUpdatedInPlace::test_another_mangas_download_changes_nothing` | `test_chapters_vm.py::test_events_of_another_series_do_nothing`, `test_events_while_another_page_is_shown_do_nothing` |
| `pages/test_detail_chapter_list.py::TestRowUpdatedInPlace::test_removed_chapter_still_refreshes_at_once` | `test_chapters_vm.py::test_changes_of_this_series_refresh_once_through_the_timer` |
| `pages/test_detail_chapter_list.py::TestLongListsBuildInBatches::test_download_of_a_row_not_built_yet_updates_the_counts` | `test_chapters_vm.py::test_progress_changes_one_row_once_per_percentage` (a row not shown emits nothing) |
| `pages/test_detail_chapter_list.py::TestLongListsBuildInBatches::test_first_rows_now_the_rest_from_the_event_loop`, `TestLongListsBuildInBatches::test_a_rebuild_drops_the_batches_still_queued`, `TestLongListsBuildInBatches::test_short_list_is_built_in_one_go`, `TestRowUpdatedInPlace::test_chapter_without_a_row_falls_back_to_a_rebuild` | `tests/qml/test_chapter_list.py::test_long_list_builds_only_the_rows_in_view` (only the rows in view exist, so there are no batches) |
| `pages/test_detail_chapter_list.py::TestLongListsBuildInBatches::test_list_layouts_raise_their_minimum_as_they_grow`, `TestLongListsBuildInBatches::test_rows_keep_their_height_when_the_list_is_rebuilt`, `TestFitsTheWindow::test_nothing_runs_past_the_right_edge`, `TestFitsTheWindow::test_a_title_of_two_lines_leaves_the_controls_whole` | `tests/qml/test_chapter_list.py::test_collapsed_list`, `test_row_anatomy` (fixed 56 px rows, one line each, elided) |
| `pages/test_mangadex_attribution.py::TestDetailPage::test_removed_group_entries_are_hidden`, `TestDetailPage::test_downloaded_chapters_stay_listed` | `test_chapter_rows.py::test_context_merges_hides_removed_groups_and_asks_pending_sparingly`, `test_row_kinds` ("Unavailable at the group's request") |
| Opening a downloaded chapter from its row (`DetailPage._read_chapter`) | `test_chapters_vm.py::test_open_only_a_chapter_on_disk`; `tests/qml/test_chapter_list.py::test_clicking_a_downloaded_row_opens_it`, `test_continue_opens_the_current_chapter`, `test_keyboard` |

Changed by decision (design S14-S15): the summary line ("N downloaded ·
N partial · N total · N new") is not carried (decision 9). Chapters sort by
the library's chapter order, not by `float()` with a 0.0 fallback
(decision 7). The size on disk is still not shown, because no per-chapter
size or path is stored (decision 11). A long list starts with the latest 12
and a "Show all" link, but only with All and Newest first. Rows are drawn
only while in view. `TestRows::test_rows_are_styled_by_role_not_their_own_sheet`
concerns widget style sheets and has no counterpart.

Interim limits: Download, Retry, Send and the filter chips arrive with S15.
"Download from chapter…" arrives with S16 and "Mark all read" with S23.

Additions:
- the list window in the page's scroller: the row positions after a
  5000 px scroll in a 400-chapter list;
- the keyboard: one tab stop; Up, Down, Home and End scroll the page to
  the current row;
- the sort menu, and the footer centred on the column;
- an empty series' text, with and without a source;
- `PageScroller.ensureSpan`.

## S15

Covers: the chapter list's filter chips and row actions. The download
request is in `test_chapter_download.py`; the chips, the actions and the
resend result are in `test_chapter_actions.py`; the page side is in
`tests/qml/test_chapter_actions.py`.

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `pages/test_detail_chapter_list.py::TestRows::test_counts_in_summary_and_chips` (the chips) | `test_chapter_actions.py::test_chips`; `tests/qml/test_chapter_actions.py::test_chips` |
| `pages/test_detail_chapter_list.py::TestRows::test_filter_shows_matching_rows_only` | `test_chapter_actions.py::test_set_filter_rebuilds_from_the_cached_read`, `test_a_filter_without_matches`; `tests/qml/test_chapter_actions.py::test_chips` |
| `pages/test_detail_chapter_list.py::TestRowUpdatedInPlace::test_with_a_filter_on_one_rebuild_is_scheduled` | `test_chapter_actions.py::test_set_filter_rebuilds_from_the_cached_read` (the rows are rebuilt from the cached read) |
| `pages/test_pages.py::TestDetailPage::test_download_passes_shared_email_settings` | `test_chapter_download.py::test_the_worker_gets_the_widget_arguments` |
| `pages/test_mangadex_attribution.py::TestDetailPage::test_download_carries_group_credit` | `test_chapter_download.py::test_the_worker_gets_the_widget_arguments` (group ids and names) |
| `pages/test_pages.py::TestDetailPage::test_partial_chapter_retry_queues_even_when_downloaded` | `test_chapter_actions.py::test_retry_of_a_partial_and_a_failed_chapter`; `tests/qml/test_chapter_actions.py::test_retry_on_failed_and_partial_rows` |
| A chapter's Download button (`DetailPage._download_chapter`: queued state and toast, missing number or URL) | `test_chapter_actions.py::test_download_queues_and_marks_the_row_at_once`, `test_a_request_that_cannot_be_made_says_why`; `test_chapter_download.py::test_a_request_that_cannot_be_made`; `tests/qml/test_chapter_actions.py::test_download_circle` |
| `pages/test_pages.py::TestDetailPage::test_undelivered_chapter_offers_send` | `test_chapter_actions.py::test_send_marks_the_row_and_asks_the_worker`, `test_resend_results`, `test_a_result_not_asked_from_this_page_does_nothing`, `test_a_resend_finishing_after_the_page_changed`; `tests/qml/test_chapter_actions.py::test_send_pill` |
| `pages/test_pages.py::TestDetailPage::test_send_needs_email_delivery`, `test_send_refused_when_manga_opted_out` | `test_chapter_actions.py::test_send_refusals` |

Changed by decision (design S14-S15): a download asked offline is refused
with the library's offline warning; one already in the queue says so
instead of asking again. A failed chapter shows Retry rather than
Download, and Enter on a row runs its main action
(`test_chapter_actions.py::test_activate_runs_the_rows_main_action`). Every
filter except All shows all its matching rows, without the footer.

Additions:
- the crowded action slot (Send, Retry and the chevron), where the title
  is elided and nothing overlaps;
- only the current row's buttons are tab stops, and focus goes back to the
  list when a focused Download turns into "Queued";
- Left and Right between the chips.

## S16

Covers: "Download chapters" on the series page. The range rules and the
dialog's view model are in `test_download_range.py`; the request for
several chapters is in `test_chapter_download.py`; the page and the dialog
are in `tests/qml/test_download_range.py`.

| Widget behaviour or test | Qt Quick counterpart |
|---|---|
| `components/test_components.py::TestDownloadFromModal::test_constructs` (the start value) | `test_download_range.py::test_bounds_and_defaults`, `test_begin_and_edits`; `tests/qml/test_download_range.py::test_the_fields_open_with_the_defaults` |
| `components/test_components.py::TestDownloadFromModal::test_invalid_chapter_does_not_call_callback`; `pages/test_pages.py::TestDetailPage::test_download_from_refuses_non_numbers` | `test_download_range.py::test_parse_refuses`, `test_accept` (nothing requested for an invalid range); `tests/qml/test_download_range.py::test_enter_does_nothing_while_nothing_can_be_queued`, `test_letters_cannot_be_typed` |
| `pages/test_pages.py::TestDetailPage::test_download_from_passes_range_and_keeps_state` (the start, 0 meaning everything, skip existing) | `test_download_range.py::test_selection`, `test_quick_picks` (Everything starts at 0 when a label has no number), `test_accept`; `tests/qml/test_download_range.py::test_quick_picks`, `test_the_check_box_skips_chapters_on_this_device`, `test_enter_queues_and_closes` |
| `test_keyboard_navigation.py::test_download_from_dialog_tab_order` | The dialog's tab order follows its items (From, To, the quick picks, the check box, Cancel, Download, the close button); `tests/qml/test_download_range.py::test_the_fields_open_with_the_defaults` checks the opening focus |
| One summary per request (`_download_all`'s batch) | `test_chapter_download.py::test_one_batch_for_the_request`, `test_the_batch_ends_when_a_request_raises`; `tests/qml/test_download_range.py::test_enter_queues_and_closes` |

Changed by decision (design S16):

- The dialog works on the chapter list the page shows. The widget asked
  the source for a fresh list first; here "Check now" on the same page
  does that, and the dialog says when there is no list yet (decision 2).
- After a request the page stays where it is and the rows read "Queued";
  the widget opened the Downloads page (decision 5).
- The library card menu's "Download all" keeps its check-path request; on
  the series page "Everything" queues now (decision 8).

Additions:
- a To field (an upper bound), decimals in both fields, three quick picks
  and an exact preview count;
- the delivery options are read once per request, not once per chapter;
- the preview follows downloads that finish while the dialog is open.

## S48

Packaging preparation: the rule for Qt's own QML files in the bundle
(`tests/unit/test_qml_filter.py`), the collection hook that applies it
(not used by a spec yet) and the `--verify-qml` start-up check
(`tests/qml/test_verify_qml.py`, `tests/unit/gui/test_main_entry.py`). No
widget test is replaced.

## S49

The desktop apps carry the Qt Quick interface. Engine-free tests only; no
widget test is replaced.

- Fonts in the notices: `tests/unit/test_third_party_notices.py` (the
  asset entries, the notices gate for an uncovered font or a missing licence
  text, the `--require` names, `check-bundle` on a folder with fonts).
- Licence metadata: `tests/unit/test_package_metadata.py`
  (`MIT AND OFL-1.1`, the OFL texts as licence files, the Docker build
  context).
- The bundle: `tests/unit/test_qml_filter.py` (forbidden libraries, the
  required QML modules, the QML debugging plugins, both specs use the hook
  and the gates).
- Every Qt import in the QML tree is a bundled module:
  `test_qml_tree.py::test_qt_imports_are_bundled_modules`.
- Every build leg, the signed macOS app and the four package checks run
  `--verify-qml`: `tests/unit/test_ci_workflows.py`.
- The packaged apps themselves are proven by the desktop build (the
  self-test's PASS line in every leg's log), not by these tests.

## S50

The reader opens a chapter (file, index, credit, top bar, message body).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_open.py::TestOpening::test_a_slow_chapter_says_so_and_opens_when_indexed` | `reader/test_session.py::test_a_slow_chapter_says_so_and_opens_when_indexed` |
| `pages/test_reader_open.py::TestOpening::test_a_quick_chapter_opens_in_the_same_call` | `reader/test_session.py::test_a_quick_chapter_is_open_when_open_returns` |
| `pages/test_reader_open.py::TestOnlyTheLastAsked::test_a_then_b_opens_only_b` | `reader/test_session.py::test_a_then_b_opens_only_b` |
| `pages/test_reader_open.py::TestOnlyTheLastAsked::test_three_in_a_row_open_the_last` | `reader/test_session.py::test_three_in_a_row_open_the_last` |
| `pages/test_reader_open.py::TestLeavingWhileOpening::test_leaving_changes_nothing` | `reader/test_session.py::test_leaving_while_opening_changes_nothing_later` (the saved position and read mark: S52, S57) |
| `pages/test_reader_open.py::TestLeavingWhileOpening::test_next_while_opening_moves_on` | the session part: `reader/test_session.py::test_a_then_b_opens_only_b`; the Next control: S58 |
| `pages/test_reader_open.py::TestFailures::test_a_missing_file_fails_at_once` | `reader/test_session.py::test_a_missing_file_fails_at_once`, `tests/qml/test_reader_open.py::test_a_missing_chapter_says_so_centred` |
| `pages/test_reader_open.py::TestFailures::test_a_removed_group_chapter_fails_at_once` | `reader/test_session.py::test_a_removed_groups_chapter_fails_without_an_index` |
| `pages/test_reader_open.py::TestFailures::test_a_corrupt_archive_fails_with_one_warning` | `reader/test_session.py::test_a_corrupt_archive_fails_with_one_warning` |
| `pages/test_reader_open.py::TestFailures::test_an_index_error_fails_and_the_reader_stays_usable` | `reader/test_session.py::test_an_index_error_fails_and_a_later_open_works` |
| `pages/test_reader_open.py::TestFailures::test_a_refused_job_opens_in_place` | `reader/test_session.py::test_a_refused_job_opens_in_place` |
| `pages/test_reader_open.py::TestFilesInUse::test_closing_while_opening_waits_for_nothing` | `reader/test_session.py::test_shutdown_while_opening` |
| `pages/test_reader_open.py::TestEnterGrace::test_entering_waits_for_nothing_a_chapter_change_still_does` | `reader/test_session.py::test_entering_waits_for_nothing_a_chapter_change_still_does` |
| `pages/test_reader_open.py::TestEnterGrace::test_a_short_chapter_entered_opens_from_the_result` | `reader/test_session.py::test_a_slow_chapter_says_so_and_opens_when_indexed` (entered, opened from the indexer's result); its restored position: S52 |
| `pages/test_reader_open.py::TestThreads::test_index_off_the_gui_thread_and_pixmaps_on_it` | the index part: `reader/test_session.py::test_the_index_runs_off_the_interface_thread`; the pixmap part: S51 |
| `pages/test_pages.py::TestReaderPage::test_constructs` | `tests/qml/test_navigation.py::test_reader_is_built_for_each_visit` |
| `pages/test_pages.py::TestReaderPage::test_legacy_title_folder_stays_contained` | `reader/test_artifact.py::test_containment`, `test_a_series_link_leaving_the_download_directory_is_ignored` |
| `pages/test_pages.py::TestReaderPage::test_invalid_chapter_label_folder_is_ignored` | `reader/test_artifact.py::test_an_invalid_chapter_label_folder_is_ignored` |
| `pages/test_pages.py::TestReaderPage::test_image_folder_chapter_still_loads` | `reader/test_artifact.py::test_the_chapter_image_folder_is_a_folder` |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_shows_mangadex_and_group_credit` | `reader/test_credit.py::test_mangadex_and_its_groups`, `tests/qml/test_reader_open.py::test_the_credit_strip` |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_removed_group_chapter_is_not_shown` | `reader/test_credit.py::test_a_removed_groups_chapter_is_unavailable`, `reader/test_session.py::test_a_removed_groups_chapter_fails_without_an_index` |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_saved_chapter_keeps_its_credit_after_refresh` | `reader/test_credit.py::test_the_saved_chapter_keeps_its_credit_after_a_refresh` |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_saved_chapter_stays_removed_after_refresh` | `reader/test_credit.py::test_the_saved_chapter_stays_removed_after_a_refresh` |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_saved_record_from_download_blocks_after_feed_drops_group` | `reader/test_credit.py::test_the_saved_record_stays_removed_after_the_feed_drops_it` (the series page's row: S16) |
| `pages/test_mangadex_attribution.py::TestReaderPage::test_other_sources_show_no_mangadex_credit` | `reader/test_credit.py::test_other_sources_have_no_credit`, `tests/qml/test_reader_open.py::test_the_credit_strip` |

Left for later slices:
- `TestFilesInUse` (the other two tests: a finished chapter's removal
  before the next index, a reopened chapter kept while indexed): S59.
- `TestZoomWhileOpening`: S55.
- `TestTabOrderWithoutPages`: S58 (the bar's other controls).
- `TestAfterASlowOpen`: S52 (restore) and S53 (paged direction).
- The rest of `pages/test_pages.py::TestReaderPage` (zoom, positions):
  S52, S55.
- `TestBodyDisposal` and `TestChromePrebuild`: not needed. They exist
  because widget page bodies and the chrome are slow to build and delete;
  the QML reader builds its page from a model (S51) and its bar once per
  visit.

## S51

The pages of an open chapter in the continuous strip (page window,
decoded image cache, strip geometry, page provider, page items).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_lazy_loading.py::TestPixmapCache::test_byte_budget_evicts_least_recent` | `reader/test_image_cache.py::test_the_byte_budget_evicts_the_least_recent` |
| `pages/test_reader_lazy_loading.py::TestPixmapCache::test_oversized_newest_entry_is_kept` | `reader/test_image_cache.py::test_an_oversized_newest_entry_is_kept` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_open_decodes_only_the_window_and_never_on_main_thread` | `reader/test_window.py::test_open_decodes_only_the_window_visible_first`; the thread part: `tests/qml/test_reader_strip.py::test_the_strip_is_shown_and_pages_are_looked_up_on_the_interface_thread` (decoding stays in the unchanged `PageLoader`) |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_scrolling_keeps_memory_bounded` | `reader/test_window.py::test_scrolling_keeps_memory_bounded`, `tests/qml/test_reader_strip.py::test_scrolling_moves_the_kept_items` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_cache_budget_holds_while_reading_through` | `reader/test_window.py::test_cache_budget_holds_while_reading_through` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_previous_chapter_results_are_ignored` | `reader/test_window.py::test_previous_chapter_results_are_ignored`, `test_a_result_for_another_token_changes_nothing` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_over_limit_page_says_it_is_too_large` | `reader/test_window.py::test_over_limit_page_says_it_is_too_large` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_failed_page_shows_placeholder_and_is_not_retried` | `reader/test_window.py::test_failed_page_shows_placeholder_and_is_not_retried`, `test_a_failure_at_a_raster_no_longer_wanted_is_ignored` (Retry: S52) |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_leaving_the_reader_releases_pages` | `reader/test_window.py::test_leaving_the_reader_releases_pages`, `test_reader_vm.py::test_the_window_opens_with_the_session_and_closes_on_leave` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_close_stops_the_page_workers` | `reader/test_window.py::test_close_stops_the_page_workers` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_hidpi_raster_is_one_pixel_per_device_pixel` | `reader/test_window.py::test_hidpi_raster_is_one_pixel_per_device_pixel` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_ratio_change_rerasters_and_keeps_pixels` | `reader/test_window.py::test_ratio_change_rerasters_and_keeps_pixels`, `test_a_page_at_its_natural_size_requests_nothing_on_a_ratio_change` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_previews_are_released_outside_the_reading_window` | `reader/test_window.py::test_previews_are_released_outside_the_reading_window` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_older_raster_previews_an_empty_page_only` | `reader/test_window.py::test_older_raster_previews_an_empty_page_only` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_reader_never_scales_pixmaps_on_the_gui_thread` | `reader/test_window.py::test_reader_never_scales_images_on_the_interface_thread` (no `scaled(` in `quick/reader` or `quick/providers/page*.py`) |
| `pages/test_reader_open.py::TestThreads::test_index_off_the_gui_thread_and_pixmaps_on_it` (the pixmap part) | `tests/qml/test_reader_strip.py::test_the_strip_is_shown_and_pages_are_looked_up_on_the_interface_thread` |
| `pages/test_reader_strip_fill.py::TestStripGeometry::test_a_long_chapter_opens_with_widgets_only_near_the_view` | `tests/qml/test_reader_strip.py::test_geometry` (items for the kept range only) |
| `pages/test_reader_strip_fill.py::TestStripGeometry::test_the_open_builds_the_pages_on_screen_and_one_each_side` | `reader/test_window.py::test_open_decodes_only_the_window_visible_first` (the kept range) |

The real size of a page, the resize debounce and very tall pages have no
widget test of their own here; they are `reader/test_window.py`
`test_real_sizes_lay_out_again_once_holding_the_position`,
`test_a_column_change_lays_out_once_after_the_debounce` and
`test_a_tall_raster_is_three_tiles`, and
`tests/qml/test_reader_strip.py::test_a_tall_page_is_sharp_over_its_whole_height`.

Not needed:
- `pages/test_reader_strip_fill.py` `TestFill`, `TestBuildOnApproach`, `TestStripSwitch`,
  `TestBodyOfAFillingStrip`, `TestSlicedRelayoutDrain`, and from
  `TestStripGeometry` the stand-in tests
  (`test_a_tick_builds_and_asks_for_the_decode_window_first`,
  `test_mixed_geometry_equals_the_whole_strip`,
  `test_relayouts_during_the_fill_keep_the_whole_strip_geometry`,
  `test_a_chapter_that_fits_has_no_stand_in`). They exist because page
  widgets are slow to make and delete, so the widget strip fills itself
  with stand-in spacers over several ticks; here only the pages of the
  kept range are items, made from a model, and the strip's size comes
  from the geometry.
- `pages/test_reader_lazy_loading.py::TestPixmapCache::test_decodes_off_thread_and_delivers_on_gui_thread`
  and `test_reset_makes_results_stale`: they test `PageLoader`, which
  is reused unchanged (its tests are in `reader/test_page_files.py`).

## S52

The place in the chapter (restore, save, autosave) and failed pages
(slot, Retry, R).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_continuous_resume_decodes_restored_position` | `reader/test_window.py::test_continuous_resume_decodes_restored_position`, `tests/qml/test_reader_strip.py::test_a_chapter_reopens_where_it_was_left` |
| `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_position_saves_and_restores_as_an_anchor` | `reader/test_position.py::test_position_saves_and_restores_as_an_anchor`, `tests/qml/test_reader_strip.py::test_the_place_is_saved_on_leaving_and_cleared_at_the_top` |
| `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_legacy_and_stale_records` | `reader/test_position.py::test_legacy_and_stale_records`, `reader/test_window.py::test_a_ratio_record_resolves_through_the_real_layout` |
| `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_late_size_correction_above_keeps_the_place` | `reader/test_window.py::test_real_sizes_lay_out_again_once_holding_the_position` (S51) |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_failed_small_page_keeps_its_message_readable` | `reader/test_window.py::test_failed_small_page_keeps_its_message_readable`, `test_a_too_large_small_page_gets_the_smaller_slot` |
| `pages/test_reader_lazy_loading.py::TestRetry::test_failed_page_retries_once_per_request` | `reader/test_window.py::test_failed_page_retries_once_per_request` |
| `pages/test_reader_lazy_loading.py::TestRetry::test_retry_keeps_the_reading_position` | `reader/test_window.py::test_retry_keeps_the_reading_position` |
| `pages/test_reader_lazy_loading.py::TestRetry::test_page_over_the_limit_is_known_at_layout_and_never_decoded` | `reader/test_window.py::test_over_limit_page_says_it_is_too_large` (S51), `test_a_too_large_page_is_never_retried` |
| `pages/test_reader_lazy_loading.py::TestRetry::test_stale_raster_failure_keeps_the_page` | `reader/test_window.py::test_a_failure_at_a_raster_no_longer_wanted_is_ignored` (S51) |
| `pages/test_reader_seek.py::TestAutosave::test_a_turn_is_saved_within_the_interval_without_a_flush` | `reader/test_session.py::test_the_autosave_starts_once_and_saves` |
| `pages/test_reader_seek.py::TestAutosave::test_resting_on_the_first_view_writes_nothing` | `reader/test_session.py::test_nothing_is_saved_while_restoring_read_or_without_pages`, `test_a_save_at_the_start_clears_the_record` |
| `pages/test_reader_seek.py::TestAutosave::test_scrolling_inside_one_tall_page_saves` | `test_reader_vm.py::test_only_the_users_moves_start_the_autosave` (a viewport height inside one page) |
| `pages/test_reader_seek.py::TestAutosave::test_teardown_never_writes_for_an_old_or_finished_chapter` | `reader/test_session.py::test_leaving_another_open_and_shutdown_save_the_chapter_left`, `test_nothing_is_saved_while_restoring_read_or_without_pages` |
| `pages/test_reader_boundary.py::TestRetryButtonsAndTabOrder::test_a_chapter_opens_without_retry_buttons`, `test_the_first_failure_makes_one_button`, `test_a_page_over_the_limit_gets_no_button`, `test_tab_reaches_retry_in_page_order_before_the_panel` (the page order part) | `tests/qml/test_reader_strip.py::test_a_failed_page_says_so_and_retries` |
| `pages/test_reader_boundary.py::TestFocusParking::test_space_on_a_retry_that_fails_again`, `test_r_with_a_retry_focused` | `tests/qml/test_reader_strip.py::test_a_failed_page_says_so_and_retries` (Enter on Retry, then R; focus stays on the page) |
| `pages/test_reader_boundary.py::TestRetryKeys` (R) | `test_reader_vm.py::test_r_retries_the_failed_pages_on_screen` |

Left for later slices:
- `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_zoom_keeps_the_page_and_offset_at_the_top`: S55.
- `pages/test_reader_boundary.py::TestRetryButtonsAndTabOrder` (the panel and paged parts),
  `TestFocusParking` (panels, zoom, chapter change, paged): S53, S55, S58.
- `pages/test_reader_boundary.py::TestRetryKeys` (the other reading keys): S56.

## S53

The single-page and two-page layouts, the layout buttons and the
interim page-turn keys.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_view_options.py::TestOptionResolution::test_series_then_global_then_builtin` | `reader/test_options.py::test_the_layout_follows_series_global_then_the_old_boolean`, `test_each_option_follows_series_global_then_built_in`, `test_a_bool_option_takes_only_a_bool`, `test_resolve_gives_the_layout_and_every_option` |
| `pages/test_reader_view_options.py::TestStorage::test_a_choice_is_set_at_once_and_written_off_the_gui_thread` | `reader/test_options.py::test_a_choice_is_set_at_once_and_written_off_the_gui_thread` |
| `pages/test_reader_view_options.py::TestStorage::test_a_series_not_in_the_config_writes_the_global_layout_later` | `reader/test_options.py::test_a_series_not_in_the_config_writes_the_global_layout_later` |
| `pages/test_reader_view_options.py::TestDirection::test_rtl_pair_puts_the_lower_page_on_the_right` | `reader/test_paged.py::test_rtl_pair_puts_the_lower_page_on_the_right`, `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarControls::test_layout_buttons_are_checkable_and_one_is_checked` | `tests/qml/test_reader_paged.py::test_the_layout_buttons_sit_at_the_bars_right` (the current one's fill and glyph), `test_reader_vm.py::test_set_layout_switches_stores_and_announces_once` |
| `pages/test_reader_view_options.py::TestToolbarControls::test_controls_take_focus_from_tab_only_in_order` (the layout part) | `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_tab_visits_every_control_once_in_order` (the layout part) | `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_arrows_on_a_layout_button_read_and_change_nothing` | `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_space_and_return_choose_a_layout_once` | `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard`, `test_reader_vm.py::test_set_layout_switches_stores_and_announces_once` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_return_activates_each_control_like_a_click` (the layout part) | `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_single_mode_prefetches_next_pages` | `reader/test_window.py::test_single_mode_prefetches_next_pages` |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_double_mode_prefetches_whole_spreads` | `reader/test_window.py::test_double_mode_prefetches_whole_spreads` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_single_page_fits_the_window_without_scrolling` | `reader/test_paged.py::test_single_page_fits_the_window_without_scrolling`, `test_the_fits` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_resize_refits_once_after_the_debounce` | `reader/test_window.py::test_resize_refits_once_after_the_debounce`, `tests/qml/test_reader_paged.py::test_a_resize_centres_the_page_again` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_two_up_wide_page_is_alone_and_steps_return` | `reader/test_window.py::test_two_up_wide_page_is_alone_and_steps_return`, `tests/qml/test_reader_paged.py::test_a_wide_page_is_alone_in_double` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_prefetched_view_shows_at_once_on_a_visible_reader` | `reader/test_window.py::test_prefetched_view_shows_at_once_on_a_visible_reader`, `tests/qml/test_reader_paged.py::test_a_turn_shows_what_was_decoded_ahead` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_open_lays_out_once_at_the_final_size` | `reader/test_window.py::test_open_lays_out_once_at_the_final_size` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_resize_keeps_a_page_read_from_its_top` | `reader/test_window.py::test_resize_keeps_a_page_read_from_its_top`, `reader/test_paged.py::test_the_centre_a_relayout_keeps` |
| `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_layout_switch_keeps_the_page` | `reader/test_window.py::test_layout_switch_keeps_the_page`, `tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_resize_then_page_turn_shows_the_page_at_once` | `reader/test_window.py::test_resize_then_page_turn_shows_the_page_at_once` |

Left for later slices:
- `pages/test_reader_lazy_loading.py::TestPagedFit::test_fit_keys_change_and_remember_the_fit`: S56 (the fit keys).
- The rest of `pages/test_reader_view_options.py`: S54 (below).

## S54

The View menu, the reading options and the notice.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_view_options.py::TestStorage::test_a_choice_writes_only_that_series_key` | `reader/test_options.py::test_a_choice_writes_only_that_series_key`, `test_reader_vm.py::test_set_option_stores_applies_and_announces_once` |
| `pages/test_reader_view_options.py::TestStorage::test_use_as_default_writes_the_six_globals_in_one_save` | `reader/test_options.py::test_use_as_default_writes_the_six_globals_in_one_save`, `test_a_failed_default_save_raises`, `test_reader_vm.py::test_use_as_default_says_so_or_shows_the_error` |
| `pages/test_reader_view_options.py::TestStorage::test_reset_removes_exactly_the_series_keys` | `reader/test_options.py::test_reset_removes_exactly_the_series_keys`, `test_reader_vm.py::test_reset_series_follows_the_defaults_again`, `test_reset_in_the_same_layout_applies_the_options` |
| `pages/test_reader_view_options.py::TestStripOptions::test_presets_set_the_column_and_keep_the_place` | `reader/test_window.py::test_presets_set_the_column_and_keep_the_place`, `test_the_medium_column_is_the_default` |
| `pages/test_reader_view_options.py::TestStripOptions::test_gap_puts_space_between_pages_and_keeps_the_place` | `reader/test_window.py::test_gap_puts_space_between_pages_and_keeps_the_place` |
| `pages/test_reader_view_options.py::TestStripOptions::test_f_does_not_change_the_strip` | `reader/test_window.py::test_fit_changes_nothing_in_the_strip`, `test_fit_lays_a_view_out_again_from_its_reading_corner` (the fit keys themselves: S56) |
| `pages/test_reader_view_options.py::TestStripOptions::test_first_page_alone_keeps_the_view_start` | `reader/test_window.py::test_first_page_alone_keeps_the_view_start`, `test_first_page_alone_is_only_stored_in_single`, `tests/qml/test_reader_view_menu.py::test_first_page_alone_shows_and_changes_the_pairing` |
| `pages/test_reader_view_options.py::TestDirection::test_continuous_ignores_the_direction` | `reader/test_window.py::test_direction_lays_nothing_out_in_single_or_the_strip`, `test_direction_swaps_the_pairs_sides_and_keeps_the_view` |
| `pages/test_reader_view_options.py::TestDirection::test_paged_open_and_direction_change_show_the_notice` | `test_reader_vm.py::test_paged_open_and_direction_change_show_the_notice`, `test_the_strip_and_the_layout_buttons_show_no_direction`, `tests/qml/test_reader_view_menu.py::test_the_notice` |
| `pages/test_reader_view_options.py::TestViewMenu::test_sections_follow_the_layout` | `tests/qml/test_reader_view_menu.py::test_the_sections_follow_the_layout_and_the_menu_sits_below_view` |
| `pages/test_reader_view_options.py::TestViewMenu::test_choosing_an_item_applies_it` | `tests/qml/test_reader_view_menu.py::test_choosing_with_the_pointer_applies_and_leaves_focus_on_the_page`, `test_reset_is_enabled_only_with_a_series_value` |
| `pages/test_reader_view_options.py::TestViewMenu::test_esc_closes_only_the_menu` | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestMenuHeadings::test_headings_are_readable_and_never_chosen` | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard`, `test_the_sections_follow_the_layout_and_the_menu_sits_below_view` |
| `pages/test_reader_view_options.py::TestToolbarControls::test_controls_take_focus_from_tab_only_in_order` (View) | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_tab_visits_every_control_once_in_order` (View) | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_return_enter_and_space_open_view_options` | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` (Return, Space) |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_auto_repeated_return_does_not_open_the_menu` | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_after_the_menu_focus_is_back_and_arrows_read` | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_menu_opened_by_mouse_leaves_focus_on_the_page` | `tests/qml/test_reader_view_menu.py::test_choosing_with_the_pointer_applies_and_leaves_focus_on_the_page` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_return_activates_each_control_like_a_click` (View) | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_text_buttons_keep_their_size_with_the_focus_ring` (View) | `tests/qml/test_reader_view_menu.py::test_the_menu_by_keyboard` |
| (no widget test) the notice's time and replacement | `reader/test_notice.py` |
| (no widget test) several options in one layout | `reader/test_window.py::test_several_changes_lay_out_once`, `test_strip_width_and_gap_lay_out_once`, `test_options_without_a_relayout_are_only_stored` |

Not ported, or left for later slices:
- `pages/test_reader_view_options.py::TestOptionResolution::test_series_not_in_library_uses_the_session_then_global`
  and `TestStorage::test_series_not_in_library_keeps_choices_for_the_session`:
  not ported; a series outside the library keeps no session choices
  (S53 decision 4, S54 decision 5).
- `pages/test_reader_view_options.py::TestPendingSaveOnClose`: covered by the settings' own flush on
  close, `test_controller.py::test_shutdown_saves_the_settings` and
  `tests/unit/test_config.py::TestSaveLater::test_flush_writes_at_once`,
  `test_a_failed_write_is_kept_and_never_retried_in_a_loop`,
  `test_flush_gives_up_after_its_timeout_and_can_be_repeated`.
- `pages/test_reader_view_options.py::TestStableChrome` and `TestChromeTheme`: not needed; the bar is
  declarative, stays across chapters and follows the palette by binding.
- `pages/test_reader_view_options.py::TestCompactToolbar`: S59 (with the number slots).
- `pages/test_reader_view_options.py::TestToolbarControls::test_zoom_buttons_are_icons_disabled_at_the_ends`
  and `test_zoom_in_stops_at_the_strip_height_limit`: S55.
- `pages/test_reader_view_options.py::TestToolbarKeyboard::test_up_down_on_a_layout_button_scroll_the_strip`:
  S56 (the key map).
- `pages/test_reader_view_options.py::TestDirection::test_forward_on_the_last_view_marks_read_once`:
  with the chapter's end (marking read).

## S55

Zoom, the reader's own wheel, drag pan and pinch.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_ctrl_wheel_counts_whole_notches` | `reader/test_input.py::test_ctrl_wheel_counts_whole_notches`, `test_reader_vm.py::test_ctrl_wheel_zooms_at_the_pointer` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_keeps_the_strip_point_under_the_cursor` | `reader/test_window_zoom.py::test_wheel_zoom_keeps_the_strip_point_under_the_cursor`, `test_a_pause_or_a_move_starts_a_new_pin`, `tests/qml/test_reader_zoom.py::test_ctrl_wheel_zooms_at_the_pointer` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_keeps_the_page_point_under_the_cursor` | `reader/test_window_zoom.py::test_wheel_zoom_keeps_the_page_point_under_the_cursor` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_on_a_page_narrower_than_the_window_clamps` | `reader/test_window_zoom.py::test_wheel_zoom_on_a_page_narrower_than_the_window_clamps` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_keyboard_zoom_centres_a_strip_that_becomes_wider` | `reader/test_window_zoom.py::test_keyboard_zoom_centres_a_strip_that_becomes_wider` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip` | `reader/test_window_zoom.py::test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_waits_for_a_pending_restore` | `reader/test_window_zoom.py::test_wheel_zoom_waits_for_a_pending_restore` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_zooming_a_page_capped_at_natural_size_decodes_nothing` | `reader/test_window_zoom.py::test_zooming_a_page_capped_at_natural_size_decodes_nothing`, `test_the_raster_follows_the_zoom_up_to_the_natural_size` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_zoom_burst_keeps_pixels_and_asks_once_after` | `reader/test_window_zoom.py::test_zoom_burst_keeps_pixels_and_asks_once_after` |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_paged_zoom_resize_and_fit_never_blank_the_view` | `reader/test_window_zoom.py::test_paged_zoom_never_blanks_the_view` (the zoom part; resize and fit: S53, S54) |
| `pages/test_reader_lazy_loading.py::TestRasterAndPreview::test_no_request_while_zoom_settles_or_after_leaving` | `reader/test_window_zoom.py::test_no_request_while_zoom_settles_or_after_leaving` |
| `pages/test_reader_lazy_loading.py::TestAnchoredPosition::test_zoom_keeps_the_page_and_offset_at_the_top` | `reader/test_window_zoom.py::test_zoom_keeps_the_page_and_offset_at_the_top` |
| `pages/test_reader_boundary.py::TestSmartKeys::test_a_turned_page_starts_at_its_reading_corner` (the zoom lines) | `reader/test_window_zoom.py::test_a_view_at_its_right_end_stays_there_after_a_keyboard_zoom` |
| `pages/test_reader_view_options.py::TestToolbarControls::test_zoom_buttons_are_icons_disabled_at_the_ends` | `tests/qml/test_reader_zoom.py::test_the_zoom_group_and_its_buttons`, `test_reader_vm.py::test_the_zoom_values_follow_the_steps` |
| `pages/test_reader_view_options.py::TestToolbarControls::test_zoom_in_stops_at_the_strip_height_limit` | `reader/test_window_zoom.py::test_zoom_in_stops_at_the_strip_height_limit` |
| `pages/test_reader_open.py::TestZoomWhileOpening::test_the_label_and_the_pages_follow_the_keys` | `test_reader_vm.py::test_the_zoom_keys`, `test_a_zoom_on_a_failed_chapter_changes_the_label_only`, `tests/qml/test_reader_zoom.py::test_the_zoom_keys_on_the_page_and_on_a_bar_control` |
| `pages/test_reader_open.py::TestZoomWhileOpening::test_a_chapter_that_fails_keeps_the_level_in_the_label` | `test_reader_vm.py::test_a_zoom_on_a_failed_chapter_changes_the_label_only` |
| `pages/test_reader_layout.py::TestZoomLadder` | `reader/test_zoom.py::test_label`, `test_can_step`; the ladder itself: `reader/test_layout.py::TestZoomLadder` (moved with the module in S63) |
| `pages/test_reader_layout.py::TestPins` | `reader/test_zoom.py::test_a_strip_pin_keeps_the_page_point_under_the_pointer`, `test_a_paged_pin_keeps_the_page_point_under_the_pointer`; the module: `reader/test_layout.py::TestPins` (moved with the module in S63) |
| (no widget test) the plain wheel, the drag and the pinch | `reader/test_input.py`, `test_reader_vm.py::test_a_plain_wheel_scrolls_as_the_users_move`, `test_a_drag_pans_from_where_it_began`, `test_a_pinch_zooms_to_the_nearest_rung`, `tests/qml/test_reader_zoom.py::test_a_plain_wheel_scrolls_the_strip_at_once`, `test_a_left_drag_pans_past_the_threshold` |
| (no widget test) entering sets 100 % | `test_reader_vm.py::test_entering_sets_100_and_another_chapter_keeps_the_zoom`, `reader/test_window_zoom.py::test_a_zoom_stays_through_another_chapter` |

Not ported, or left for later slices:
- `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_out_at_the_end_never_reads`: S57 (the read rule).
- `pages/test_reader_lazy_loading.py::TestZoomInput::test_position_saved_after_wheel_zoom_reopens_the_same`: covered by
  `reader/test_window_zoom.py::test_zoom_keeps_the_page_and_offset_at_the_top` and
  `test_reader_vm.py::test_entering_sets_100_and_another_chapter_keeps_the_zoom`; the reopen
  through the bar: S58.
- `pages/test_reader_boundary.py::TestFocusParking::test_zoom_with_a_paged_retry_focused`: not
  applicable (a zoom keeps the Retry item and its focus; its keys reach the reader), covered by
  `tests/qml/test_reader_zoom.py::test_the_zoom_keys_on_the_page_and_on_a_bar_control`.

## S56

The key map, the paged wheel's turns, the click zones and the mouse's Back
and Forward buttons.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_boundary.py::TestSmartKeys::test_space_scrolls_the_page_then_turns` | `reader/test_turning.py::test_space_scrolls_the_page_then_turns`, `test_the_steps`, `test_reader_vm.py::test_reading_keys_turn_left_to_right_and_page_up_lands_at_the_bottom` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_held_keys_stop_at_the_first_and_last_view` | `reader/test_turning.py::test_held_keys_stop_at_the_first_and_last_view`, `reader/test_input.py::test_held_keys_read_and_letters_wait` |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_page_keys_move_most_of_a_screen_and_arrows_stay` (without N and P) | `reader/test_turning.py::test_page_keys_move_most_of_a_screen_and_arrows_stay`, `test_edges_and_half_steps`, `test_reader_vm.py::test_reading_keys_scroll_the_strip_as_the_users_move` |
| `pages/test_reader_boundary.py::TestPagedWheel::test_wheel_turns_once_per_notch_and_once_per_fine_gesture` | `reader/test_input.py::test_wheel_turns_once_per_notch_and_once_per_fine_gesture`, `test_reader_vm.py::test_a_notch_over_a_fitting_page_turns`, `tests/qml/test_reader_input.py::test_a_wheel_notch_turns_a_fitting_page_and_the_cursor` |
| `pages/test_reader_boundary.py::TestPagedWheel::test_wheel_stops_at_the_page_edge_and_turns_after_a_pause` (without the end panel) | `reader/test_input.py::test_wheel_stops_at_the_page_edge_and_turns_after_a_pause`, `test_reader_vm.py::test_the_paged_wheel_turns_at_the_edge` |
| `pages/test_reader_boundary.py::TestPagedWheel::test_horizontal_wheel_never_turns` | `reader/test_input.py::test_horizontal_wheel_never_turns`, `test_reader_vm.py::test_a_notch_over_a_fitting_page_turns` |
| `pages/test_reader_boundary.py::TestClicks::test_zones_follow_the_visual_direction` | `reader/test_input.py::test_the_click_zones`, `test_reader_vm.py::test_zones_follow_the_visual_direction`, `tests/qml/test_reader_input.py::test_a_click_on_a_side_third_turns` |
| `pages/test_reader_boundary.py::TestClicks::test_two_fast_clicks_turn_two_views` | `tests/qml/test_reader_input.py::test_two_fast_clicks_turn_two_views` |
| `pages/test_reader_boundary.py::TestClicks::test_a_drag_pans_and_never_turns` | `tests/qml/test_reader_input.py::test_a_drag_pans_and_never_turns` |
| `pages/test_reader_boundary.py::TestClicks::test_click_zones_off_and_continuous_never_turn` | `test_reader_vm.py::test_click_zones_off_and_continuous_never_turn`, `test_click_zones_value` |
| `pages/test_reader_boundary.py::TestClicks::test_mouse_back_and_forward_turn_but_never_cross` (the turning part) | `test_reader_vm.py::test_mouse_back_and_forward_turn` (the buttons themselves: live check) |
| `pages/test_reader_boundary.py::TestClickZonesSetting::test_click_zones_reads_only_a_real_boolean` | stays with the configuration's own test; `test_reader_vm.py::test_click_zones_value` (the reader reads only a real `True`) |
| `pages/test_reader_boundary.py::TestRetryKeys::test_arrows_read` | `tests/qml/test_reader_strip.py::test_reading_keys_on_a_retry_button_read` |
| `pages/test_reader_lazy_loading.py::TestPagedFit::test_fit_keys_change_and_remember_the_fit` | `test_reader_vm.py::test_fit_keys_change_and_remember_the_fit`, `tests/qml/test_reader_input.py::test_the_fit_rows_show_their_keys` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_arrows_on_a_layout_button_read_and_change_nothing` | `tests/qml/test_reader_input.py::test_arrows_on_a_layout_button_read_and_change_nothing` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_up_down_on_a_layout_button_scroll_the_strip` | `tests/qml/test_reader_input.py::test_up_down_on_a_layout_button_scroll_the_strip` |
| (no widget test) the key map as one table | `reader/test_input.py::test_the_key_map`, `test_reader_vm.py::test_reading_keys_turn_right_to_left`, `test_later_letters_are_not_used_yet`, `test_escape_goes_back` |
| (no widget test) the slots never raise | `test_reader_vm.py::test_keys_clicks_and_buttons_never_raise` |

Not ported, or left for later slices:
- `pages/test_reader_boundary.py::TestClicks::test_zone_clicks_show_the_panel_and_never_cross`: S57 (chapter panels).
- The crossing parts of `pages/test_reader_boundary.py::TestClicks::test_mouse_back_and_forward_turn_but_never_cross` and of
  `TestPagedWheel` (the end panel): S57.
- `pages/test_reader_boundary.py::TestContinuousBoundary::test_held_keys_end_and_wheel_never_arm_or_cross`
  and `test_arming_is_dropped`: S57.
- N and P in `TestContinuousBoundary::test_page_keys_move_most_of_a_screen_and_arrows_stay`, and G:
  S58; F and F11: S60 (`test_reader_vm.py::test_the_fullscreen_keys_are_used_and_never_turn`).

## S57

The read rule, marking read with the tracker update, the end and start
panels, the strip's arming and changing the chapter (N, P, the panels'
buttons, a second key press).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_boundary.py::TestPagedBoundary::test_end_panel_then_a_calm_second_press_crosses` | `reader/test_turning.py::test_end_panel_then_a_calm_second_press_crosses`, `test_the_end_panel_waits_for_the_chapter_to_be_read`, `tests/qml/test_reader_chapters.py::test_the_end_panel_replaces_the_last_view` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_held_keys_stop_at_the_first_and_last_view` | `reader/test_turning.py::test_held_keys_show_no_panel`, `test_held_keys_stop_at_the_first_and_last_view` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_backward_at_the_start_opens_the_previous_at_its_place` | `reader/test_turning.py::test_backward_at_the_start_shows_the_start_panel_and_crosses`, `test_reader_chapters_vm.py::test_n_and_p_open_the_neighbours` (the previous chapter opens at its saved place: `reader/test_session.py::test_open_reads_the_saved_place`) |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_start_panel_leaves_forward_to_the_first_view` | `reader/test_turning.py::test_start_panel_leaves_forward_to_the_first_view` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_restored_unread_last_view_marks_on_the_first_forward` | `reader/test_turning.py::test_restored_unread_last_view_marks_on_the_first_forward`, `test_reader_chapters_vm.py::test_a_restored_last_view_marks_on_the_first_forward` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_panel_survives_zoom_fit_and_resize_not_a_layout_switch` | `reader/test_window_boundary.py::test_panel_survives_zoom_fit_and_resize_not_a_layout_switch` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_home_and_end_leave_a_panel_and_never_show_one` | `reader/test_turning.py::test_home_and_end_leave_a_panel_and_never_show_one` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_no_next_chapter_then_a_download_reveals_it` (the panel part) | `test_reader_chapters_vm.py::test_a_download_for_the_series_shows_the_next_chapter`, `test_strip_panel_values` |
| `pages/test_reader_boundary.py::TestSmartKeys` (Space on a panel) | `reader/test_turning.py::test_space_on_a_panel_turns` |
| `pages/test_reader_boundary.py::TestClicks::test_zone_clicks_show_the_panel_and_never_cross` | `reader/test_turning.py::test_pointer_turns_show_the_panel_and_never_cross`, `tests/qml/test_reader_chapters.py::test_the_panel_keeps_its_presses_and_the_back_zone_leaves_it` |
| `pages/test_reader_boundary.py::TestClicks::test_mouse_back_and_forward_turn_but_never_cross` (the crossing part) and `TestPagedWheel` (the end panel) | `reader/test_turning.py::test_pointer_turns_show_the_panel_and_never_cross` (the wheel and the mouse buttons turn as `POINTER`) |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_press_again_at_the_bottom_crosses` | `reader/test_turning.py::test_press_again_at_the_bottom_crosses`, `test_reader_chapters_vm.py::test_arming_shows_the_notice_and_a_calm_press_crosses` |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_arming_is_dropped` | `reader/test_turning.py::test_arming_is_dropped_when_late_or_by_a_back_key`, `test_reader_chapters_vm.py::test_arming_is_dropped` (scroll, wheel, mouse, relayout, back) |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_held_keys_end_and_wheel_never_arm_or_cross` | `reader/test_turning.py::test_held_keys_and_end_never_arm`, `test_reader_chapters_vm.py::test_arming_is_dropped[wheel]` |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_no_next_chapter_never_arms`, `test_a_waiting_restore_never_arms` | `reader/test_turning.py::test_no_arming_without_a_next_chapter_or_unread`, `reader/test_window_boundary.py::test_nothing_is_read_while_restoring_or_without_a_layout` |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_chapter_that_fits_marks_on_the_first_press_then_crosses` | `test_reader_chapters_vm.py::test_a_chapter_that_fits_is_marked_after_its_first_layout`, `reader/test_turning.py::test_press_again_at_the_bottom_crosses` |
| `pages/test_reader_boundary.py::TestContinuousBoundary::test_end_panel_survives_every_relayout` | `reader/test_window_boundary.py::test_the_tail_is_content_not_chapter`, `test_the_tail_stays_from_chapter_to_chapter_and_paged_ignores_it` |
| `pages/test_reader_boundary.py::TestPanelIsNotReading` | `reader/test_window_boundary.py::test_the_tail_is_content_not_chapter`, `test_reader_chapters_vm.py::test_a_zoom_that_shows_the_end_never_marks` |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_tab_between_the_end_panel_buttons`, `test_tab_into_the_strip_reveals_the_control` | `tests/qml/test_reader_chapters.py::test_tab_onto_the_strip_panel_shows_it_without_reading`, `reader/test_window_boundary.py::test_reveal_makes_the_smallest_move` |
| `pages/test_reader_boundary.py::TestBoundaryKeyboard::test_arrows_from_a_layout_button_reach_the_panel_and_cross` | `tests/qml/test_reader_chapters.py::test_arrows_from_a_layout_button_reach_the_panel_and_cross` |
| `pages/test_reader_boundary.py::TestBoundaryKeyboard::test_panel_buttons_take_tab_focus_and_activate_with_return` | `tests/qml/test_reader_chapters.py::test_panel_buttons_take_tab_focus_and_activate_with_return` |
| `pages/test_reader_boundary.py::TestBoundaryKeyboard::test_a_click_on_the_next_button_leaves_focus_on_the_page` | `tests/qml/test_reader_chapters.py::test_a_click_on_the_next_button_leaves_focus_on_the_page` |
| `pages/test_reader_boundary.py::TestFocusParking::test_leaving_a_paged_panel_parks_on_the_page` | `tests/qml/test_reader_chapters.py::test_leaving_a_paged_panel_parks_on_the_page` |
| `pages/test_reader_boundary.py::TestArmingNotice::test_disarm_hides_the_notice`, `test_another_notice_is_not_hidden_by_disarm` | `test_reader_chapters_vm.py::test_arming_is_dropped`, `test_disarming_leaves_another_notice` |
| `pages/test_reader_lazy_loading.py::TestZoomInput::test_wheel_zoom_out_at_the_end_never_reads` | `test_reader_chapters_vm.py::test_a_zoom_that_shows_the_end_never_marks` |
| `pages/test_reader_trackers.py::test_reaching_the_last_page_sends_the_chapter_once` | `reader/test_session.py::test_trackers_get_a_newly_read_chapter_only`, `test_mark_read_once` |
| `pages/test_reader_trackers.py::test_reopening_a_finished_chapter_sends_nothing` | `reader/test_session.py::test_trackers_get_a_newly_read_chapter_only` |
| `pages/test_reader_trackers.py::test_opening_moving_downloading_and_navigating_send_nothing` | `reader/test_session.py::test_trackers_get_a_newly_read_chapter_only` (opening, saving the place and another chapter send nothing) |
| (no widget test) the read rule in the strip | `test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once`, `test_the_readers_own_move_to_the_end_never_marks`, `test_a_forward_key_and_wheel_mark_with_the_end_on_screen` |
| (no widget test) the paged read rule | `test_reader_chapters_vm.py::test_paged_arrival_on_the_last_view_marks`, `test_a_single_view_chapter_marks_on_opening` |
| (no widget test) the neighbour order | `reader/test_chapters.py` (all), `reader/test_session.py::test_neighbours_and_later_chapters` |
| (no widget test) the panels' texts | `test_reader_chapters_vm.py::test_strip_panel_values`, `test_paged_panel_values`, `test_no_neighbours_no_hints` |
| (no widget test) N and P | `test_reader_chapters_vm.py::test_n_and_p_open_the_neighbours`, `test_n_without_a_next_chapter_says_so`, `test_n_works_on_a_failed_chapter` |
| (no widget test) the slots never raise | `test_reader_chapters_vm.py::test_the_panel_slots_never_raise` |
| (no widget test) the strip panel's place | `tests/qml/test_reader_chapters.py::test_the_strip_panel_sits_under_the_last_page` |

Not ported, or left for later slices:
- `pages/test_reader_boundary.py::TestPagedBoundary::test_no_next_chapter_then_a_download_reveals_it`
  (the bar's Next button): S58.
- `TestHudPlacement` (with the bottom bar), and the tab-order tests that include the slider or the
  page field (`TestFocusIsNotReading::test_tab_from_the_toolbar_to_the_page_field`,
  `test_go_to_page_from_the_page_keeps_the_view`): S58.
- `pages/test_reader_boundary.py::TestFocusIsNotReading::test_qt_focus_scroll_alone_is_guarded`,
  `test_tab_out_of_the_strip_is_guarded`, `test_the_guard_is_restored`, `test_parking_moves_no_guard`:
  not applicable (the strip does not scroll to a focused item by itself; only `reveal` moves it,
  as the reader's own move).
- `pages/test_reader_boundary.py::TestFocusParking::test_r_leaves_a_focused_panel_button`,
  `test_strip_relayout_returns_focus_to_the_panel`, `test_inactive_window_is_parked_too`: not ported
  yet (the parking itself is covered by `test_leaving_a_paged_panel_parks_on_the_page`).

## S58

The bottom bar (the page field, the percentage, the seek slider, go to
page) and the top bar's Prev and Next.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_seek.py::TestSeekSlider::test_range_follows_the_views` | `test_reader_seek_vm.py::test_range_follows_the_views`, `reader/test_seek.py::test_paged_progress_names_the_view` |
| `pages/test_reader_seek.py::TestSeekSlider::test_drag_previews_only_then_jumps_once_on_release` | `test_reader_seek_vm.py::test_drag_previews_only_then_jumps_once_on_release`, `test_a_release_without_a_press_does_nothing`, `tests/qml/test_reader_bottom_bar.py::test_held_click_previews_then_a_drag_ends_in_one_jump` |
| `pages/test_reader_seek.py::TestSeekSlider::test_a_release_from_an_earlier_chapter_does_nothing` | `test_reader_seek_vm.py::test_a_release_from_an_earlier_chapter_does_nothing` |
| `pages/test_reader_seek.py::TestSeekSlider::test_right_to_left_mirrors_the_slider`, `test_the_accent_stays_on_the_read_side` | `test_reader_seek_vm.py::test_right_to_left_mirrors_the_slider`, `tests/qml/test_reader_bottom_bar.py::test_the_accent_stays_on_the_read_side` |
| `pages/test_reader_seek.py::TestGrooveClicks::test_every_click_between_steps_jumps_once`, `TestSeekSlider::test_groove_click_jumps_there` | `tests/qml/test_reader_bottom_bar.py::test_every_click_between_steps_jumps_once` |
| `pages/test_reader_seek.py::TestGrooveClicks::test_same_spot_twice_jumps_twice_and_a_turn_never_jumps` | `tests/qml/test_reader_bottom_bar.py::test_same_spot_twice_jumps_twice_and_a_turn_never_jumps` |
| `pages/test_reader_seek.py::TestGrooveClicks::test_a_click_leaves_focus_where_it_was` | `tests/qml/test_reader_bottom_bar.py::test_every_click_between_steps_jumps_once` (the slider), `test_a_click_on_the_field_gives_the_focus_back` (the page field) |
| `pages/test_reader_seek.py::TestSeekSlider::test_keys_on_the_slider_read_and_the_wheel_is_ignored` | `tests/qml/test_reader_bottom_bar.py::test_keys_on_the_slider_read_and_the_wheel_is_ignored` |
| `pages/test_reader_seek.py::TestJumpsNeverRead::test_paged_jump_to_the_last_view_leaves_it_unread` | `test_reader_seek_vm.py::test_paged_jump_to_the_last_view_leaves_it_unread` |
| `pages/test_reader_seek.py::TestJumpsNeverRead::test_continuous_jump_to_the_end_leaves_it_unread` | `test_reader_seek_vm.py::test_continuous_jump_to_the_end_leaves_it_unread` |
| `pages/test_reader_seek.py::TestJumpsNeverRead::test_a_jump_leaves_the_end_panel` | `reader/test_window_jumps.py::test_a_jump_leaves_the_end_panel` |
| `pages/test_reader_seek.py::TestJumpsNeverRead::test_continuous_jump_puts_the_page_top_at_the_top` | `reader/test_window_jumps.py::test_continuous_jump_puts_the_page_top_at_the_top`, `test_a_jump_drops_a_saved_place_still_waiting` |
| `pages/test_reader_seek.py::TestGoToPage::test_g_opens_the_field_and_enter_jumps` | `tests/qml/test_reader_bottom_bar.py::test_g_opens_the_field_and_enter_jumps`, `test_reader_seek_vm.py::test_g_asks_for_the_page_entry_only_with_pages` |
| `pages/test_reader_seek.py::TestGoToPage::test_empty_input_and_esc_change_nothing` | `tests/qml/test_reader_bottom_bar.py::test_empty_input_and_esc_change_nothing` |
| `pages/test_reader_seek.py::TestGoToPage::test_the_open_field_owns_every_key` | `tests/qml/test_reader_bottom_bar.py::test_the_open_field_owns_every_key` |
| `pages/test_reader_seek.py::TestGoToPage::test_keyboard_activation_returns_focus_to_the_field` | `tests/qml/test_reader_bottom_bar.py::test_keyboard_activation_returns_focus_to_the_field` |
| `pages/test_reader_seek.py::TestGoToPage::test_a_chapter_change_closes_the_field` | `tests/qml/test_reader_chapters.py::test_a_chapter_change_closes_the_page_entry` |
| `pages/test_reader_seek.py::TestGoToPage::test_two_page_opens_the_view_holding_the_page` | `test_reader_seek_vm.py::test_two_page_opens_the_view_holding_the_page` |
| (no widget test) go to page clamps | `test_reader_seek_vm.py::test_go_to_page_clamps`, `reader/test_seek.py::test_empty_unit_text_and_page_index` |
| `pages/test_reader_seek.py::TestDisplayBounds::test_paged_views_and_panels` | `test_reader_seek_vm.py::test_paged_views_and_panels` |
| `pages/test_reader_seek.py::TestDisplayBounds::test_one_unit_and_an_unopenable_chapter` | `test_reader_seek_vm.py::test_one_unit_and_an_unopenable_chapter`, `tests/qml/test_reader_bottom_bar.py::test_a_chapter_without_pages_skips_the_slider_and_field` |
| `pages/test_reader_seek.py::TestDisplayBounds::test_continuous_read_rule_puts_the_slider_at_its_end` | `reader/test_seek.py::test_strip_progress_and_the_read_rule` |
| `pages/test_reader_seek.py::TestDisplayBounds::test_nothing_in_either_bar_moves` | `tests/qml/test_reader_bottom_bar.py::test_nothing_in_either_bar_moves` |
| `pages/test_reader_view_options.py::TestToolbarKeyboard::test_tab_visits_every_control_once_in_order` | `tests/qml/test_reader_bottom_bar.py::test_keyboard_activation_returns_focus_to_the_field` (the page's whole order), `tests/qml/test_reader_chapters.py::test_panel_buttons_take_tab_focus_and_activate_with_return` (with Next) |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_tab_from_the_toolbar_to_the_page_field`, `test_go_to_page_from_the_page_keeps_the_view` | `tests/qml/test_reader_bottom_bar.py::test_keys_on_the_slider_read_and_the_wheel_is_ignored`, `test_g_opens_the_field_and_enter_jumps` |
| `pages/test_reader_open.py::TestTabOrderWithoutPages` | `tests/qml/test_reader_bottom_bar.py::test_a_chapter_without_pages_skips_the_slider_and_field` |
| `pages/test_reader_view_options.py::TestCompactToolbar::test_narrow_window_keeps_every_control_whole` | `tests/qml/test_reader_bottom_bar.py::test_narrow_window_keeps_every_control_whole` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_no_next_chapter_then_a_download_reveals_it` (the bar's Next button) | `test_reader_seek_vm.py::test_prev_and_next_follow_the_downloads`, `tests/qml/test_reader_chapters.py::test_prev_and_next_sit_before_the_layouts` |
| (no widget test) the page's name with its place | `test_reader_seek_vm.py::test_the_page_name_follows_the_place` |
| (no widget test) the autosave after a jump | `test_reader_seek_vm.py::test_a_jump_to_the_current_place_starts_no_autosave`, `test_drag_previews_only_then_jumps_once_on_release` |
| (no widget test) the slots never raise | `test_reader_seek_vm.py::test_the_bar_slots_never_raise` |
| (no widget test) the bars' boxes | `tests/qml/test_reader_bottom_bar.py::test_the_bar_boxes` |

Not ported, or left for later slices:
- `pages/test_reader_boundary.py::TestHudPlacement`: not ported, decision 5.
- `TestDisplayBounds::test_nothing_in_either_bar_moves` with three-digit page counts: the engine
  test chapter has 13 pages; the page field and the percentage have fixed widths, so a longer
  text cannot move a control.

## S59

Removing a chapter after reading it and prefetching the next one.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_removal_runs_exactly_once` | `reader/test_removal.py::test_removal_runs_exactly_once` |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_next_chapter_removes_the_finished_one` | `reader/test_removal.py::test_leaving_removes_at_the_first_idle_tick`, `reader/test_session.py::test_the_next_chapter_queues_the_finished_one` |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_close_removes_before_the_final_state_flush` | `test_reader_vm.py::test_close_removes_before_the_final_state_flush` |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_removal_waits_for_a_running_decode`, `test_removal_past_the_deadline_is_kept_and_retried`, `test_next_waits_for_a_lane_render_then_removes_once`, `test_a_finished_pdf_is_removed_after_its_document_closes` | `reader/test_removal.py::test_removal_waits_for_a_running_decode` (leaving never waits, decision 2: a file in use waits for a later tick) |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_close_waits_for_a_lane_render_then_removes` | `reader/test_removal.py::test_close_waits_then_removes`, `test_close_with_a_file_in_use_keeps_it_and_says_so` |
| `pages/test_reader_boundary.py::TestPagedBoundary::test_remove_after_read_through_the_panel` | `test_reader_chapters_vm.py::test_remove_after_read_through_the_panel`, `reader/test_session.py::test_the_next_chapter_queues_the_finished_one` |
| `pages/test_reader_strip_fill.py::TestBodyOfAFillingStrip::test_remove_after_read_with_a_strip_still_filling`, `pages/test_reader_open.py::TestBodyDisposal::test_the_finished_chapter_is_removed_while_its_body_waits` | `reader/test_session.py::test_the_next_chapter_queues_the_finished_one` (the new chapter untouched), `reader/test_removal.py::test_removal_waits_for_a_running_decode` |
| `test_app_state_flush.py::TestRemoveAfterReadAtClose::test_a_close_that_saves_the_state_removes_the_chapter_once` | `reader/test_removal.py::test_close_waits_then_removes`, `test_reader_vm.py::test_close_removes_before_the_final_state_flush` |
| `test_app_state_flush.py::TestRemoveAfterReadAtClose::test_closing_without_saving_the_settings_still_removes_the_chapter` | `test_reader_vm.py::test_close_removes_before_the_final_state_flush` (the reader's close reads the state's save only), `test_close_with_a_failed_save_keeps_the_chapter` |
| `pages/test_reader_prefetch.py::TestPrefetchGating::test_disabled_by_default_no_prefetch` | `reader/test_prefetch.py::test_disabled_by_default_no_prefetch` |
| `pages/test_reader_prefetch.py::TestPrefetchGating::test_auto_mode_never_prefetches` | `reader/test_prefetch.py::test_auto_mode_never_prefetches` |
| `pages/test_reader_prefetch.py::TestPrefetchGating::test_manual_mode_prefetches_immediate_next` | `reader/test_prefetch.py::test_manual_mode_prefetches_immediate_next`, `test_reader_chapters_vm.py::test_opening_a_chapter_prefetches_after_the_first_layout` |
| `pages/test_reader_prefetch.py::TestPrefetchGating::test_next_already_downloaded_is_skipped` | `reader/test_prefetch.py::test_the_next_chapter_already_downloaded_does_nothing` |
| `pages/test_reader_prefetch.py::TestPrefetchGating::test_stale_cache_forces_lookup_then_prefetches_successor`, `TestFallbackAndRefresh` (the lookups) | `reader/test_prefetch.py::test_stale_cache_forces_lookup_then_prefetches_successor`, `test_a_missing_cache_forces_the_lookup`, `test_a_check_of_someone_else_is_ignored`, `test_one_check_waits_at_a_time` |
| `pages/test_reader_prefetch.py::TestDuplicatePrevention::test_prefetch_twice_queues_once` | `reader/test_prefetch.py::test_prefetch_twice_queues_once` |
| `pages/test_reader_prefetch.py::TestFallbackAndRefresh::test_download_completion_refreshes_next_controls`, `TestContinuousFooter::test_prefetch_completion_reveals_footer`, `test_prefetch_completion_reveals_labelled_footer` | `test_reader_chapters_vm.py::test_prefetch_completion_reveals_next`, `test_the_fallback_check_refreshes_next` |
| `pages/test_reader_prefetch.py::TestOfflineSkip` | `reader/test_prefetch.py::test_offline_no_ops_prefetch`, `test_no_network_object_means_online` |
| `pages/test_reader_prefetch.py::TestLabelledChapterNumbers` | `reader/test_prefetch.py::test_prefetch_resolves_labelled_successor`, `test_prefetch_resolves_labelled_current_chapter`, `test_unparseable_current_chapter_skips`, `test_next_entry` |
| `pages/test_reader_prefetch.py::TestDownloadKwargsPropagation` | `reader/test_prefetch.py::test_prefetch_uses_configured_delivery_settings`, `test_prefetch_passes_shared_email_settings` |
| (no widget test) the reader's own checks and failures | `reader/test_prefetch.py::test_an_entry_without_a_url_is_not_requested`, `test_a_failing_worker_never_raises`, `test_no_manga_or_chapter_does_nothing`, `test_reader_chapters_vm.py::test_closing_unsubscribes_check_complete`, `test_no_prefetch_is_deferred_with_the_setting_off` |
| (no widget test) the removal's other cases | `reader/test_removal.py::test_nothing_is_removed_while_the_chapter_is_open`, `test_a_chapter_opened_again_keeps_its_file`, `test_a_refusing_trash_keeps_the_file_and_the_record`, `test_a_file_already_gone_is_dropped_from_the_state`, `test_the_setting_turned_off_removes_nothing`, `test_only_a_real_true_removes`, `test_a_folder_chapter_is_moved_whole`, `test_close_without_a_saved_state_removes_nothing`, `test_nothing_runs_after_close`, `test_a_failing_removal_never_raises`; `reader/test_session.py::test_marking_read_notes_the_removal_only_with_the_setting_on`, `test_leaving_the_reader_queues_it`, `test_reopening_the_finished_chapter_keeps_it`, `test_the_removed_chapter_has_no_artifact_path` |

No counterpart:
- `test_app_state_flush.py::TestRemoveAfterReadAtClose::test_a_failed_final_save_after_a_removal_says_the_chapter_may_be_gone`
  and `pages/test_reader_fullscreen.py::TestClose::test_refused_close_stays_fullscreen_and_working`:
  the new interface asks nothing at close; a failed final save is logged by the controller.
- `pages/test_reader_prefetch.py::TestDuplicatePrevention::test_worker_drops_duplicate_task_id`, `TestSilentFallbackErrors`,
  `TestSilentFallbackCompletions`: the worker's and the controller's (correlated checks stay out of
  toasts and notifications); not the reader's.
- `pages/test_reader_prefetch.py::TestContinuousFooter::test_footer_builds_without_successor`, `test_footer_labels_downloaded_successor`:
  the end panel's texts, S57 (`test_reader_chapters_vm.py::test_strip_panel_values`).

## S60

Fullscreen: entering and leaving, the floating bars, the hidden cursor.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_reader_fullscreen.py::TestEnterAndLeave::test_f_enters_and_leaves_a_normal_window` | `test_reader_fullscreen_vm.py::test_f_enters_and_leaves_a_normal_window` |
| `pages/test_reader_fullscreen.py::TestEnterAndLeave::test_a_maximized_window_is_maximized_again` | `test_chrome_native.py::test_fullscreen_remembers_maximized`, `test_leaving_a_window_that_is_not_fullscreen_changes_nothing`, `tests/qml/test_reader_fullscreen.py::test_the_real_window_goes_fullscreen_and_back` |
| `pages/test_reader_fullscreen.py::TestEnterAndLeave::test_the_button_is_checked_by_the_state` | `test_reader_fullscreen_vm.py::test_f11_and_the_button_do_the_same`, `tests/qml/test_reader_fullscreen.py::test_the_button_enters_and_shows_its_state`, `test_the_button_sits_at_the_end_of_the_bar` |
| `pages/test_reader_fullscreen.py::TestWaysOut::test_every_way_out_restores_the_window` | `test_reader_fullscreen_vm.py::test_every_way_out_restores_the_window` |
| `pages/test_reader_fullscreen.py::TestWaysOut::test_left_from_outside_keeps_that_state` | `test_reader_fullscreen_vm.py::test_left_from_outside_keeps_that_state`, `test_a_late_fullscreen_state_is_waited_for` |
| `pages/test_reader_fullscreen.py::TestWaysOut::test_minimizing_keeps_fullscreen` | `test_reader_fullscreen_vm.py::test_minimizing_keeps_fullscreen`, `test_chrome_native.py::test_minimized_follows_the_window` |
| `pages/test_reader_fullscreen.py::TestClose` (lines 335-395) | the new interface asks nothing at close; `test_reader_fullscreen_vm.py::test_close_leaves_the_window_alone` |
| `pages/test_reader_fullscreen.py::TestEscOrder::test_field_then_fullscreen_then_the_reader` | `test_reader_fullscreen_vm.py::test_esc_leaves_fullscreen_before_the_reader` (the field takes Esc first in QML: `tests/qml/test_reader_bottom_bar.py::test_empty_input_and_esc_change_nothing`) |
| `pages/test_reader_fullscreen.py::TestEscOrder::test_the_menu_takes_esc_first` | `tests/qml/test_reader_fullscreen.py::test_the_menu_takes_esc_first` |
| `pages/test_reader_fullscreen.py::TestBanner::test_hidden_in_fullscreen_and_back_as_the_network_is` | `test_reader_fullscreen_vm.py::test_the_credit_is_hidden_in_fullscreen_and_back` (the offline banner is already hidden in the reader) |
| `pages/test_reader_fullscreen.py::TestBars::test_edges_show_and_a_pause_hides` | `reader/test_fullscreen.py::test_edges_show_and_a_pause_hides`, `test_reader_fullscreen_vm.py::test_the_pointer_near_an_edge_shows_the_bars` |
| `pages/test_reader_fullscreen.py::TestBars::test_a_pointer_over_a_shown_bar_keeps_it` | `reader/test_fullscreen.py::test_a_pointer_over_a_shown_bar_keeps_it` |
| `pages/test_reader_fullscreen.py::TestBars::test_bars_float_at_the_edges`, `TestBarsChangeNoLayout::test_showing_and_hiding_the_bars_moves_nothing` | `tests/qml/test_reader_fullscreen.py::test_bars_float_at_the_edges`, `reader/test_fullscreen.py::test_bars_start_hidden_and_pinned_bars_start_shown` |
| `pages/test_reader_fullscreen.py::TestPinning::test_focus_in_a_bar_keeps_them` | `tests/qml/test_reader_fullscreen.py::test_tab_shows_the_bars_and_keeps_the_windowed_order`, `reader/test_fullscreen.py::test_pinned_bars_never_hide`, `test_unpinning_starts_the_wait` |
| `pages/test_reader_fullscreen.py::TestPinning::test_the_page_field_and_a_held_slider_keep_them` | `test_reader_fullscreen_vm.py::test_the_page_field_and_a_held_slider_keep_them`, `tests/qml/test_reader_fullscreen.py::test_g_shows_the_bars_and_enter_returns_to_the_page` |
| `pages/test_reader_fullscreen.py::TestPinning::test_the_open_menu_keeps_them` | `test_reader_fullscreen_vm.py::test_the_open_menu_keeps_them`, `tests/qml/test_reader_fullscreen.py::test_the_menu_takes_esc_first` |
| `pages/test_reader_fullscreen.py::TestPinning::test_a_chapter_that_cannot_open_keeps_them` | `test_reader_fullscreen_vm.py::test_a_chapter_that_cannot_open_keeps_the_bars` |
| `pages/test_reader_fullscreen.py::TestTabAndGoToPage::test_tab_shows_the_bars_and_keeps_the_windowed_order` | `tests/qml/test_reader_fullscreen.py::test_tab_shows_the_bars_and_keeps_the_windowed_order`, `test_a_hidden_bar_is_shielded` |
| `pages/test_reader_fullscreen.py::TestTabAndGoToPage::test_g_shows_the_bars_and_enter_returns_to_the_page` | `tests/qml/test_reader_fullscreen.py::test_g_shows_the_bars_and_enter_returns_to_the_page` |
| `pages/test_reader_fullscreen.py::TestCursor::test_hides_after_a_rest_and_returns_on_a_move` | `reader/test_fullscreen.py::test_hides_after_a_rest_and_returns_on_a_move`, `tests/qml/test_reader_fullscreen.py::test_the_cursor_hides_on_the_page` |
| `pages/test_reader_fullscreen.py::TestCursor::test_never_over_a_bar_with_a_menu_or_a_button_down` | `reader/test_fullscreen.py::test_never_over_a_bar_pinned_or_held`, `test_a_press_counts_as_activity`, `test_reader_fullscreen_vm.py::test_a_drag_keeps_the_cursor`, `test_a_press_and_a_drag_show_the_cursor` |
| `pages/test_reader_fullscreen.py::TestCursor::test_an_inactive_window_shows_it` | `ReaderInput.qml`'s `Window.window.active` term; `tests/qml/test_reader_fullscreen.py::test_the_cursor_hides_on_the_page` covers the active window (the inactive one is a live check) |
| `pages/test_reader_fullscreen.py::TestCursor::test_every_way_out_shows_it` | `test_reader_fullscreen_vm.py::test_every_way_out_restores_the_window`, `reader/test_fullscreen.py::test_leave_shows_the_cursor_and_drops_the_bars` |
| `pages/test_reader_fullscreen.py::TestCursor::test_a_message_body_takes_it_directly` (lines 868-900) | `tests/qml/test_reader_fullscreen.py::test_the_cursor_hides_on_the_page`: one input item lies under every body |
| `pages/test_reader_fullscreen.py::TestGeometryNeverReadsFullscreen::test_entering_and_leaving_never_read` | `test_reader_fullscreen_vm.py::test_entering_and_leaving_never_read` |
| `pages/test_reader_fullscreen.py::TestGeometryNeverReadsFullscreen::test_paged_keeps_the_view` | `tests/qml/test_reader_fullscreen.py::test_paged_keeps_the_view` |
| `pages/test_reader_fullscreen.py::TestGeometryNeverReadsFullscreen::test_leaving_the_reader_from_fullscreen_keeps_it_unread` | `test_reader_fullscreen_vm.py::test_leaving_the_reader_from_fullscreen_keeps_it_unread` |
| `pages/test_reader_fullscreen.py::TestChapterChange::test_n_a_crossing_and_the_panel_keep_it`, `test_a_chapter_still_opening_keeps_it` | `test_reader_fullscreen_vm.py::test_n_a_crossing_and_the_panel_keep_it`, `test_a_chapter_still_opening_keeps_it` |
| `pages/test_reader_fullscreen.py::TestFKeys::test_f_never_changes_the_fit` | `test_reader_fullscreen_vm.py::test_f_never_changes_the_fit` |
| `pages/test_reader_fullscreen.py::TestFKeys::test_held_keys_and_ctrl_f_do_nothing` | `test_reader_fullscreen_vm.py::test_held_keys_and_ctrl_f_do_nothing`, `reader/test_input.py::test_the_key_map`, `test_held_keys_read_and_letters_wait` |
| `pages/test_reader_fullscreen.py::TestHudInFullscreen::test_the_notice_clears_a_shown_bottom_bar`, `TestNoticeFollowsTheBody::test_the_entry_notice_follows_the_fullscreen_resize`, `test_the_bottom_bar_moves_a_shown_notice`, `test_a_windowed_resize_moves_a_shown_notice` (lines 1118-1277) | `tests/qml/test_reader_fullscreen.py::test_the_notice_clears_a_shown_bottom_bar` (the notice's place is a binding on the body and the bottom bar, so a resize moves it without a new time) |
| `pages/test_reader_fullscreen.py::TestHudInFullscreen::test_disarm_keeps_the_fullscreen_notice` | `test_reader_fullscreen_vm.py::test_disarm_keeps_the_fullscreen_notice` |
| `pages/test_reader_fullscreen.py::TestNoticeFollowsTheBody::test_a_quick_leave_takes_the_entry_notice`, `test_another_notice_stays_and_follows_the_leave` | `test_reader_fullscreen_vm.py::test_a_quick_leave_takes_the_entry_notice`, `test_another_notice_stays_and_follows_the_leave` |
| `pages/test_reader_fullscreen.py::TestFocusNeverUnderTheBars` (lines 1449-1834) | `tests/qml/test_reader_fullscreen.py::test_a_bar_over_the_focused_control_is_withheld` (the Retry under the top bar withholds it; a pin wins); the rule is the same for every page control and panel |
| (no widget test) fullscreen only on the reader, without a chrome, the pointer while windowed | `test_reader_fullscreen_vm.py::test_only_the_reader_enters`, `test_without_a_chrome_fullscreen_still_works`, `test_the_pointer_is_ignored_while_windowed`, `reader/test_fullscreen.py::test_a_pointer_outside_the_window_wants_nothing`, `test_the_widget_values` |

Not ported, or left for later slices:
- `pages/test_reader_fullscreen.py::TestFocusStaysOnScreen` and `TestNoticeClearOfFocus` (lines 1956-2275): open: parity
  audit (S61). Scrolling a focused control back into view after leaving fullscreen and placing
  the notice above a focused page control are not in S60.
- The window buttons and title-bar insets in the reader's bar: the custom chrome slices.

## M4

Reader fixes after use. Where the widget reader behaves the same, it stays.

| Change | Tests |
|---|---|
| A label without a number ("Extra") reads after the numbered chapters: the state stores the downloaded list with such labels counted as 0, so the list now goes into reading order first (the widget reader trusted the stored list) | `reader/test_chapters.py::test_a_label_without_a_number_is_read_after_the_numbered_chapters` |
| A page the indexer can't read keeps its place as a failed page with Retry, so the page count stays right (the widget reader dropped it) | `reader/test_unreadable.py`, `tests/qml/test_reader_strip.py::test_an_unreadable_page_keeps_its_place_and_fails` |
| B, W, H and O say the new fit ("Fit: Width"), the View menu's words (no notice in the widget reader) | `test_reader_vm.py::test_fit_keys_change_and_remember_the_fit` |
| A strip view at the bottom stays there when the end panel grows (its read mark), so the next forward key arms and says so | `reader/test_window_boundary.py::test_a_view_at_the_bottom_stays_there_when_the_tail_changes`, `test_reader_chapters_vm.py::test_the_read_mark_growing_the_panel_keeps_the_bottom` |
| View is at least 56 px wide and never elides its word | `tests/qml/test_reader_view_menu.py::test_the_view_button` |
| `clickZones` holds from a paged chapter's first open values (the strip has none) | `test_reader_vm.py::test_click_zones_hold_from_the_first_open` |

Kept as in the widget reader: only Ctrl+0 resets the zoom (a plain 0 does
nothing; the widget's `pages/reader_input.py` reads `Key_0` with Ctrl
only), and the page field goes to the nearest page for a number past
either end (the widget's `_jump_to_page_number` clamps;
`test_reader_seek_vm.py::test_go_to_page_clamps`).

## S17

The Search page: the query, streaming results, progress and summary,
offline and the Sources pill.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestSearchPage::test_renders` | `tests/qml/test_search_page.py::test_the_top_follows_the_prototype` |
| `pages/test_pages.py::TestSearchPage::test_empty_query_does_nothing` | `test_search_vm.py::test_an_empty_query_does_nothing` |
| `pages/test_pages.py::TestSearchPage::test_result_probes_chapter_count_by_default` | `test_search_vm.py::test_each_result_asks_for_its_chapter_count` |
| `pages/test_pages.py::TestSearchPage::test_result_skips_chapter_count_when_off` | `test_search_vm.py::test_the_setting_off_asks_for_none` |
| `test_accessibility_names.py::test_search_result_add_says_what_it_adds` | `test_search_model.py::test_names`, `tests/qml/test_search_page.py::test_rows_follow_the_prototype` |
| `test_accessibility_names.py::test_search_field_is_named` | `tests/qml/test_search_page.py::test_enter_searches_and_the_button_too` |
| (no widget test) the seq taken at once, answers between two searches, a late complete | `test_search_vm.py::test_stale_results_are_dropped`, `test_answers_between_two_searches_are_dropped`, `test_a_late_complete_of_an_old_search_changes_nothing` |
| (no widget test) rows inserted one at a time in source order | `test_search_model.py::test_rows_keep_the_popularity_order_of_their_sources`, `test_a_row_is_inserted_not_reset`, `test_insert_row_keeps_keys_findable`, `tests/qml/test_search_page.py::test_a_streamed_row_keeps_focus_on_the_focused_add` |
| (no widget test) offline, in library, Ctrl+K and Ctrl+F, Tab order | `test_search_vm.py::test_offline_refuses_at_once`, `test_in_library_follows_the_library`, `tests/qml/test_search_page.py::test_offline_disables_the_button`, `test_in_library_is_not_a_button`, `test_ctrl_k_from_the_library_focuses_the_field`, `test_tab_order` |

Left for S18: `TestSearchPage::test_source_failures_open_on_request`,
`test_long_source_failures_are_bounded_and_marked_partial`,
`test_search_failure_total_is_bounded` (the failure details) and
`test_no_recent_chip_row` (the recent searches). The worker's search tests
in `tests/unit/gui/test_workers.py` stay as they are: the worker is reused.

## S18

The Search page's details: why sources failed, the language filter and
the recent searches (SR04, SR07, SR09).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestSearchPage::test_source_failures_open_on_request` | `test_search_failures.py::test_the_text`, `test_errors_are_redacted`, `test_search_vm.py::test_a_failed_source_offers_the_details`, `test_the_panel_toggles_and_a_new_search_closes_it` (no notification), `tests/qml/test_search_page.py::test_the_failure_panel` |
| `pages/test_pages.py::TestSearchPage::test_long_source_failures_are_bounded_and_marked_partial` | `test_search_failures.py::test_failures_are_kept_whole_within_the_bounds`, `test_one_error_is_cut_at_the_source_bound`, `test_the_notice`, `test_search_vm.py::test_copy_puts_the_full_text_on_the_clipboard` |
| `pages/test_pages.py::TestSearchPage::test_search_failure_total_is_bounded` | `test_search_failures.py::test_search_failure_total_is_bounded` |
| `pages/test_pages.py::TestSearchPage::test_no_recent_chip_row` | Replaced by design: the new page shows the recent searches. `test_search_vm.py::test_a_search_is_recorded_as_recent`, `test_a_search_without_sources_is_not_recorded`, `test_run_recent_sets_the_field_and_searches`, `tests/qml/test_search_page.py::test_recent_chips_show_when_idle_and_run` |
| (no widget test) the language of a source and the filter | `seams/test_languages.py` (all), `test_search_vm.py::test_ticked_languages_narrow_the_sources`, `test_the_summary_text`, `test_the_choice_is_stored_and_read_back`, `test_a_malformed_stored_value_is_none`, `test_clear_unticks_everything`, `test_ticked_languages_without_a_source_refuse_the_search`, `test_the_meta_names_the_language`, `test_without_the_seam_the_pill_is_hidden`, `test_search_model.py::test_the_meta_names_the_language` |
| (no widget test) the Language pill and panel, Install, Copy details by keyboard | `tests/qml/test_search_page.py::test_the_pills`, `test_the_language_panel_opens_under_the_pill`, `test_ticking_keeps_the_panel_open_and_updates_the_pill`, `test_the_find_field_filters_the_list`, `test_esc_closes_and_returns_focus_to_the_pill`, `test_the_list_never_passes_232`, `test_copy_details_is_reachable_by_tab_and_activates_with_return`, `test_search_vm.py::test_install_opens_settings_advanced` |

## S19

Queueing after a check (DL11): `core/admission.py`, called by the
controller after its own check handling (`test_admission.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestDownloadsQueueing`: `test_explicit_download_queues_manual_manga`, `test_queued_jobs_carry_shared_email_settings`, `test_queued_jobs_stay_local_without_email_delivery`, `test_only_explicit_requests_are_marked_explicit`, `test_background_sweep_does_not_queue_manual_manga`, `test_background_sweep_queues_entry_without_mode`, `test_correlated_check_complete_does_not_toast_manual_results`, `test_explicit_download_skips_already_downloaded`, `test_redownload_request_queues_saved_chapters`, `test_redownload_flag_needs_an_explicit_request`, `test_large_explicit_request_admits_each_missing_chapter_once` | `test_admission.py`, same names |
| `pages/test_pages.py::TestDownloadsQueueing`: `test_auto_badge_clears_after_batch_finishes`, `test_auto_badge_keeps_failed_batch_count`, `test_auto_badge_accounts_for_skipped_downloaded_chapters`, `test_overlapping_duplicate_check_waits_for_original_terminal_event`, `test_immediate_terminal_event_settles_pre_registered_task`, `test_unrelated_same_title_completion_does_not_consume_batch` | `test_admission.py`, same names (the window's download handlers are the controller's batches) |
| `pages/test_pages.py::TestDownloadsQueueing::test_check_that_checked_nothing_claims_no_success`, `test_check_with_results_keeps_its_outcome` | `test_admission.py`, same names (toasts, check history, the "Synced" nudge); the widget sidebar's sync text is not part of this slice |
| `pages/test_pages.py::TestDownloadsQueueing::test_manual_badge_unchanged_after_download_error`, `..._after_download_cancelled`, `test_auto_batch_cancelled_uses_task_id_title_fallback` | `test_new_chapters.py` (S06) |
| `pages/test_pages.py::TestDownloadsPage::test_check_error_toast_is_short_and_redacted` | `test_admission.py`, same name |
| `pages/test_reader_prefetch.py::TestSilentFallbackErrors::test_downloads_toast_skipped_for_correlated_error` | `test_admission.py::test_check_error_toast_is_short_and_redacted` (its last step) |
| `pages/test_downloads_page.py::test_admission_says_what_really_happened`, `test_second_identical_request_is_only_already_queued`, `test_admission_reads_per_manga_not_per_chapter`, `test_retry_failed_admission_queues_saved_chapters`, `test_redownload_names_only_saved_chapters_as_again` | `test_admission.py`, same names |
| `pages/test_downloads_page.py::test_sidebar_counts_the_queue_after_an_explicit_request` | `test_admission.py`, same name (`downloads_admitted` carries the count; the sidebar reads it) |
| (no widget test) the order and the one toast | `test_admission.py::test_auto_series_are_queued_after_the_controller_handled_the_check`, `test_one_toast_per_check`, `test_nothing_is_queued_while_closing`, `test_a_failed_retry_check_ends_the_retry`, `test_a_correlated_check_keeps_the_retry_waiting`, `test_an_admission_error_is_logged_and_does_not_escape`, `test_the_check_handling_logs_no_error` |

The Downloads page's active downloads (DL01-DL06, DL10): `models/downloads.py`,
`viewmodels/downloads.py` and the page (`test_downloads_model.py`,
`test_downloads_vm.py`, `tests/qml/test_downloads_page.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_downloads_page.py::test_cancel_all_disabled_when_empty`, `test_cancel_all_noop_when_empty`, `test_cancel_all_confirms_when_cancelling`, `test_cancel_all_drops_queued_flags`, `test_stopped_source_turns_the_button_into_resume` | `test_downloads_vm.py`, same names (the confirm question is new: decision 6) |
| `pages/test_downloads_page.py::test_queued_again_shows_waiting_without_old_pages`, `test_failed_row_queued_again_has_no_error`, `test_failed_redownload_row_says_the_copy_is_kept`, `test_failed_rows_dismiss_and_clear_keep_their_records`, `test_live_work_keeps_cancel_all`, `test_held_and_stopped_rows_follow_the_worker`, `test_many_events_cost_one_refresh`, `test_completion_timer_does_not_move_a_restarted_row`, `test_cancel_of_an_earlier_attempt_keeps_the_new_row`, `test_older_attempt_events_leave_the_new_row` | `test_downloads_vm.py`, same names (a waiting chapter is in "Up next", not a row; holds are lines per source) |
| `pages/test_downloads_page.py::test_a_saved_row_moves_after_its_delay_and_never_on_a_deleted_page` | `test_downloads_vm.py::test_a_saved_row_moves_after_its_delay`, `test_close_drops_subscriptions_and_timers`, `test_a_closed_view_model_with_a_spent_delay_goes_with_its_last_reference` |
| `pages/test_pages.py::TestDownloadsPage::test_pause_all_toggles_worker_flag`, `test_cancel_all_drains_queue` | `test_downloads_vm.py`, same names |
| `pages/test_pages.py::TestDownloadsPage::test_stats_cards_built` | Replaced by design (the stat cards are the status line, plan D22): `test_downloads_vm.py::test_status_line` |
| `pages/test_pages.py::TestDownloadsPage::test_tab_switch` | Replaced by design: the page has no tabs; History comes with S19b |
| `pages/test_downloads_page.py::test_header_keeps_its_title_whole_with_the_widest_controls` | Replaced: the header wraps its buttons under the title; `tests/qml/test_downloads_page.py::test_layout_follows_the_prototype` |
| `pages/test_downloads_page.py::test_new_rows_wait_hidden_and_show_together`, `test_removed_or_replaced_rows_are_never_shown`, `test_a_row_that_fails_to_show_stays_pending_and_the_list_recovers` | Replaced: rows are model rows inserted once and changed in place, never hidden widgets; `test_downloads_model.py::test_upsert_inserts_once_then_changes_only_the_given_roles`, `test_remove_and_clear_failed` |
| (no widget test) the texts, "Up next", a failure while waiting, the cover and source, the per-source resume, rows before the page | `test_downloads_vm.py::test_status_line`, `test_up_next_names_four_and_counts_the_rest`, `test_up_next_drops_tasks_the_worker_forgot`, `test_partial_and_saved_texts`, `test_progress_with_zero_total_is_zero`, `test_a_row_takes_the_library_cover_and_the_source`, `test_an_error_while_waiting_shows_a_failed_row`, `test_resume_source_uses_resume_all_without_a_per_source_call`, `test_rows_exist_before_the_page_was_opened`, `test_launch_backend.py::test_build_services_gives_a_downloads_view_model` |
| (no widget test) the page | `tests/qml/test_downloads_page.py` (all), `tests/qml/test_navigation.py::test_each_destination_shows_its_page` |

Left for S19b: `pages/test_downloads_page.py::test_retry_failed_button_follows_the_records`
and `test_history_shows_kindle_and_deletion_status`.

## S19b

The Downloads page's history (DL07 history by day, DL08 filter and retry
failed, DL09 open folder, MO06 "Sent to Kindle"): `models/history.py`,
`viewmodels/download_history.py` and the page's history section
(`test_download_history.py`, `tests/qml/test_downloads_history.py`).
Departures from the widget: failed records are rows of the history, a
failed row's Retry lists its series again, the list shows the newest 50
until "Show all", and history rows are never dismissed.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_downloads_page.py::test_history_shows_kindle_and_deletion_status` | `test_download_history.py`, same name (the tag and "local copy deleted" in place of "Sent · deleted"; no "Read" for a deleted copy) |
| `pages/test_downloads_page.py::test_retry_failed_button_follows_the_records` | `test_download_history.py`, same name (the label is "Retry n failed") |
| The widget page's Completed tab (`_move_to_completed`; the "completed" rows of `pages/test_downloads_page.py` and `pages/test_pages.py::TestDownloadsPage`) | Replaced by design: saved chapters leave the active card and are rows of the history; `tests/qml/test_downloads_history.py::test_a_saved_row_offers_read` |
| (no widget test) the merge, day labels, meta texts, filter, collapse, read, the folder and the refresh rules | `test_download_history.py` (all) |
| (no widget test) the section | `tests/qml/test_downloads_history.py` (all) |


## S20

The "Add manga" dialog (DG01, DG02, DG04, SH07): `core/add_series.py`,
`viewmodels/add_manga.py` and `Dialogs/AddMangaDialog.qml`
(`test_add_series.py`, `test_add_manga_vm.py`,
`tests/qml/test_add_manga_dialog.py`).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestAddMangaModal::test_constructs` | `test_add_manga_vm.py::test_constructs` |
| `pages/test_pages.py::TestAddMangaModal::test_unknown_url_does_not_show_callout` | `test_add_manga_vm.py::test_unknown_url_does_not_show_callout` (the address is refused and named in a red callout: decision 2), `tests/qml/test_add_manga_dialog.py::test_typing_an_address_shows_the_callout` |
| `test_cover_fallback_policy.py::TestAddManga::test_blocked_skips_mangadex`, `test_allowed_uses_mangadex` | `test_add_manga_vm.py`, same names |
| (no widget test) the address rule, the title, the duplicates, the entry and its write | `test_add_series.py` (all) |
| (no widget test) the draft, adding, the toast with Open, offline, the cover, a failed save | `test_add_manga_vm.py` (all), `test_launch_backend.py::test_the_search_signal_opens_the_dialog` |
| (no widget test) the dialog and its entry points | `tests/qml/test_add_manga_dialog.py` (all), `tests/qml/test_title_bar.py::test_add_button_emits_add_requested`, `tests/qml/test_navigation.py::test_shortcuts_change_pages`, `tests/qml/test_library_home.py::test_first_launch_cards` |


## S21

Series editing and the source finder (DT12 edit: title, addresses,
delay, rename guards; DT13 choose a source by search):
`core/edit_series.py`, `core/cover_lookup.py`, `viewmodels/edit_series.py`,
`viewmodels/source_finder.py`, `models/found_sources.py`,
`Dialogs/EditSeriesDialog.qml` and `Dialogs/SourceFinderDialog.qml`
(`test_edit_series.py`, `test_edit_series_vm.py`, `test_source_finder.py`,
`tests/qml/test_edit_series_dialog.py`,
`tests/qml/test_source_finder_dialog.py`). Departures from the widget:
addresses are judged as they are typed and "Save changes" waits for a
valid one; a series with a source cannot be saved with an empty primary
address; a rename waits while chapters of the series are queued or
downloading; the finder has no paste field (the edit field takes a
pasted address) and no "Other titles" list (that list belongs to the
tracker import, S37).

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestDetailPage::test_source_free_entry_shows_no_source_and_takes_a_url` | `test_edit_series_vm.py`, same name |
| `pages/test_pages.py::TestMangaRemoval::test_rename_onto_a_title_with_history_is_refused` | `test_edit_series.py::test_title_problem_order` |
| `pages/test_detail_trackers.py::test_choose_source_writes_the_source_only` | `test_edit_series_vm.py`, same name |
| `components/test_source_chooser.py::test_one_hit_is_never_taken_for_the_user` | `test_source_finder.py`, same name |
| `components/test_source_chooser.py::test_addresses_pass_the_engine_rule` | `test_source_finder.py`, same name (the pasted address part: the edit field, `test_edit_series_vm.py::test_notes`) |
| `components/test_source_chooser.py::test_failures_caps_and_late_events_change_nothing` | `test_source_finder.py`, same name |
| `components/test_source_chooser.py::test_by_keyboard_and_back_to_the_control_that_opened_it` | `tests/qml/test_source_finder_dialog.py::test_esc_closes_the_finder_then_the_edit_dialog` |
| `components/test_source_chooser.py::test_no_stray_window_at_any_step` | `tests/qml/test_edit_series_dialog.py`, same name |
| The chooser's paste field and "Other titles" list | Not carried: the paste field is the edit dialog's address field; other titles belong to the tracker import (S37) |
| (no widget test) the draft, the entry shapes, the guards, the save and its rename | `test_edit_series.py` (all) |
| (no widget test) the notes, saving, the page, the cover, pending downloads, the finder step | `test_edit_series_vm.py` (all), `test_launch_backend.py::test_the_edit_dialog_is_made_at_start` |
| (no widget test) the sweep, its caps and its events | `test_source_finder.py` (all) |
| (no widget test) the dialogs, the series page's links and the stacked finder | `tests/qml/test_edit_series_dialog.py` (all), `tests/qml/test_source_finder_dialog.py` (all), `tests/qml/test_detail_cards.py::test_tab_order` |


## S22

Removing a series (DT14 from the series page, with optional history and
files; LB17 from the library card menu): `core/remove_series.py`,
`viewmodels/remove.py` and `Dialogs/RemoveSeriesDialog.qml`
(`test_remove_series.py`, `test_remove_vm.py`,
`tests/qml/test_remove_dialog.py`). Departures from the widget: a second
box moves the series' managed download folder to the system trash (only
offered when it has downloaded chapters and the folder is safe; a refused
trash keeps the files and says so); with the files moved and the history
kept, its downloaded records are dropped; the series' queued and running
downloads are cancelled; the effects text names both boxes.

| Widget test | Qt Quick counterpart |
|---|---|
| `pages/test_pages.py::TestMangaRemoval::test_both_entry_points_show_the_same_dialog` | `test_remove_vm.py`, same name; `tests/qml/test_remove_dialog.py::test_the_page_button_opens_it`, `test_the_menu_item_opens_it_and_focus_returns_to_the_card` |
| `pages/test_pages.py::TestMangaRemoval::test_default_keeps_history_and_files` | `test_remove_series.py`, same name |
| `pages/test_pages.py::TestMangaRemoval::test_opt_in_deletes_history_but_not_files` | `test_remove_series.py`, same name (the Downloads history part: the history is built from the state, `test_download_history.py`) |
| `pages/test_pages.py::TestMangaRemoval::test_opt_in_deletes_history_logged_before_a_rename` | `test_remove_series.py`, same name |
| `pages/test_pages.py::TestMangaRemoval::test_purge_after_renaming_history_without_a_state_entry` | `test_remove_series.py`, same name (the rename through `core/edit_series.py`) |
| `pages/test_pages.py::TestMangaRemoval::test_cancel_changes_nothing` | `test_remove_vm.py`, same name; `tests/qml/test_remove_dialog.py::test_cancel_has_the_focus_and_return_does_not_remove` |
| `pages/test_pages.py::TestMangaRemoval::test_library_counts_ignore_kept_history` | `test_remove_series.py`, same name (the library view-model's total and chip count) |
| `components/test_components.py::TestRemoveMangaModal::test_defaults_keep_history_and_cancel_is_default` | `test_remove_vm.py::test_both_entry_points_show_the_same_dialog`; `tests/qml/test_remove_dialog.py::test_cancel_has_the_focus_and_return_does_not_remove` |
| `components/test_components.py::TestRemoveMangaModal::test_checkbox_updates_text_and_result` | `test_remove_vm.py::test_effects_follow_the_boxes`; `tests/qml/test_remove_dialog.py::test_the_boxes_toggle_by_click_and_space_and_change_the_text` |
| `components/test_components.py::TestRemoveMangaModal::test_checkbox_label_fits_the_modal` | `tests/qml/test_remove_dialog.py::test_the_panel_follows_the_prototype` (the box rows are full width and wrap) |
| `components/test_components.py::TestRemoveMangaModal::test_title_markup_is_shown_literally` | `test_remove_vm.py::test_a_title_with_markup_is_shown_as_typed` (the labels are plain text) |
| (no widget test) the files box, the trash, the cancelled downloads, the removal record, the toasts | `test_remove_series.py` (all), `test_remove_vm.py` (all), `test_launch_backend.py::test_the_remove_dialog_is_made_at_start` |
| (no widget test) the dialog, the page row and the card menu item | `tests/qml/test_remove_dialog.py` (all), `tests/qml/test_library_tools.py::test_right_click_opens_the_card_menu_at_the_pointer`, `tests/qml/test_detail_cards.py::test_tab_order`, `tests/qml/test_edit_series_dialog.py::test_the_panel_follows_the_prototype` |


## S23

Undo, the primary swap and mark all read; all four are real, without a
widget counterpart. The undo offer (`seams/undo.py`) lives as long as its
toast (`Toasts.show(..., on_close=)`); a removal's chosen deletions and a
mark's tracker update wait until the offer ends. The swap exchanges the
first two usable stored sources and clears the pending-backup records
(so does an edit that changes the primary address); a new primary that
lists far more chapters may make the suspicious-batch guard hold the next
automatic batch, as changing the primary address always could.

| Row | Qt Quick tests |
|---|---|
| DT07, "Make primary" on the sources card | `test_primary_swap.py` (all), `test_detail_cards.py::test_sources_map`, `tests/qml/test_detail_swap_and_marks.py::test_make_primary_swaps_the_card` |
| DT15, Undo after Remove | `test_undo.py` (all), `test_toasts.py::test_on_close_runs_once_when_the_toast_times_out` and the other `on_close` tests, `test_remove_series.py::test_nothing_is_deleted_while_the_offer_stands` to `test_cancelled_downloads_are_named_not_restarted`, `test_remove_vm.py::test_remove_toasts_and_closes`, `test_a_refused_trash_at_the_end_says_the_files_stayed`, `test_undo_is_offered_for_every_removal`, `test_nothing_is_deleted_while_the_offer_stands`, `test_the_offer_ending_carries_out_the_chosen_deletions`, `test_closing_carries_out_a_pending_deletion`, `test_undo_after_both_boxes_restores_everything`, `tests/qml/test_detail_swap_and_marks.py::test_remove_then_undo_shows_the_series_again` |
| DT26, "Mark all read" with Undo | `test_read_marks.py` (all), `tests/qml/test_detail_swap_and_marks.py::test_mark_all_read_updates_the_rows_and_undo_brings_them_back`, `test_mark_all_read_is_disabled_when_all_are_read`, `test_the_header_pills_follow_the_prototype` |
| MO02, "Swap with primary" in Edit | `test_edit_series_vm.py::test_the_draft_swap_swaps_fields_only`, `test_swap_needs_the_backup_on_and_both_addresses`, `test_an_edit_that_keeps_the_primary_keeps_the_pending_records`, `tests/qml/test_detail_swap_and_marks.py::test_swap_with_primary_exchanges_the_two_fields` |

## Completion pass

Features of the design without their real backend yet are built in full
over sample seams (`quick/seams/`, listed by `runtime.stub_seams`), so no
interface text says a feature is missing
(`test_no_stub_wording.py`).

| Feature | Seam | Tests |
|---|---|---|
| DG03, finding a series by name in "Add manga" (the matches, the pick card, "Choose the sources myself", the no-match box) | `seams/add_by_name.py` (`SearchAddByName`, the real source search) | `seams/test_add_by_name_search.py` (all), `test_add_by_name.py` (all), `test_launch_backend.py::test_finding_by_name_searches_for_real_on_two_channels`, `test_add_manga_vm.py::test_constructs`, `tests/qml/test_add_by_name_dialog.py` (all), `tests/qml/test_add_manga_dialog.py::test_both_modes_can_be_chosen`, `test_the_title_bar_button_and_ctrl_n_open_it`, `tests/qml/test_library_home.py::test_first_launch_cards` |
| DT29, reading a chapter that is not on disk online from the series page (the rows' "reads online" lines, opening them, the facts and Manual hint texts, the read button and the library's Continue) | `seams/read_online.py` (`SourceReadOnline`, the chapter's pages fetched from its source) | `seams/test_read_online_source.py` (all), `seams/test_read_online_cache.py` (all), `test_chapter_rows.py::test_rows_that_read_online`, `test_context_knows_what_reads_online`, `test_chapters_vm.py::test_a_chapter_that_reads_online_opens`, `test_without_online_reading_a_chapter_is_downloaded_not_opened`, `test_the_rows_follow_the_network_and_the_setting`, `test_detail_vm.py::test_the_facts_and_hint_follow_reading_online`, `test_the_read_button_opens_the_next_chapter_online`, `test_library_home.py::test_continue_reads_online_when_it_can`, `test_launch_backend.py::test_reading_online_is_shared`, `tests/qml/test_chapter_list.py::test_a_row_that_reads_online_opens_on_click`, `test_enter_opens_a_row_that_reads_online`, `test_a_row_not_on_disk_has_no_hover_fill` |
| RD51, a chapter read online in the reader (opening from the seam's folder, a saved copy first, the folder let go, a failed open and R, reading recorded but never as a download, online neighbours, the online line and "Download this chapter", the end hint) | `seams/read_online.py` (`SourceReadOnline`), `reader/online.py` | `reader/test_online.py` (all), `seams/test_read_online_source.py` (all), `test_launch_backend.py::test_reading_online_is_shared`, `tests/qml/test_reader_online.py` (all) |

## S24

The Sources page: the count line, the sources the library uses with their
health, rechecking and excluding them. The widget page's three-column
active cards and its letter groups are replaced by the prototype's one
card of rows; its per-language header counts move to the language choice
of S25. "Recheck all" probes the sources the library uses only.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSourcesPage::test_renders` | `tests/qml/test_sources_page.py::test_layout_follows_the_prototype`, `tests/qml/test_navigation.py` (the sources heading) |
| `pages/test_pages.py::TestSourcesPage::test_recheck_health_dispatches` | `test_sources_vm.py::test_recheck_all_probes_the_active_sources_once`, `tests/qml/test_sources_page.py::test_recheck_all_disables_itself_while_running` |
| `pages/test_pages.py::TestSourcesPage::test_lang_chip_toggle`, `test_lang_of_classifies_domain` | S25 below |
| SO01, the count line | `test_source_list.py::test_counts`, `test_sources_vm.py::test_active_rows_are_the_library_sources_by_domain`, `test_exclude_writes_the_list_and_changes_the_count_line` |
| SO02, the active list and its health | `test_source_list.py::test_library_sources_reads_both_entry_forms`, `test_library_sources_is_sorted_by_domain`, `test_sources_vm.py::test_health_words_tones_and_latency`, `test_checked_text_uses_the_later_time`, `test_never_checked_has_no_time`, `test_a_series_added_inserts_a_row_and_a_removed_one_leaves`, `test_empty_library`, `test_health_line_is_unchanged_for_the_series_page`, `tests/qml/test_sources_page.py::test_rows_show_their_health`, `test_empty_active_card`, `test_the_row_names_itself_for_assistive_technology` |
| SO03, recheck one, recheck all, exclude | `test_source_list.py::test_set_excluded_adds_and_removes_sorted`, `test_the_first_change_seeds_the_default_selection_first`, `test_a_failed_save_puts_the_list_back`, `test_sources_vm.py` (the recheck, busy, exclude and include tests), `tests/qml/test_sources_page.py::test_the_more_button_opens_the_menu_and_focus_returns`, `test_exclude_marks_the_row_and_the_menu_item_changes`, `test_keyboard_reaches_every_control` |
| MO05, the "checked" texts age while the page is shown | `test_sources_vm.py::test_the_minute_timer_runs_only_while_the_page_is_current`, `test_events_elsewhere_only_mark_it_stale`, `test_many_events_cost_one_refresh`, `test_close_drops_subscriptions_and_timers` |
| SO06, the scraper updates card and the "Scrapers updated" dialog, on `seams/scraper_updates.py` (`ReleaseScraperUpdates`: the latest release on Check, its page on Update now, the sources a new version added) | `seams/test_scraper_updates_release.py` (all), `test_scraper_updates_vm.py` (all), `test_add_by_name.py::test_the_seams_name_their_samples`, `test_launch_backend.py::test_scraper_updates_are_made_at_start_on_the_releases`, `test_no_stub_wording.py::test_the_scraper_card_never_claims_an_update_it_did_not_make`, `tests/qml/test_scraper_updates.py` (all), `tests/qml/test_sources_page.py::test_layout_follows_the_prototype` |

## S25

The grid of every supported source under the active card: one tile per
scraper (its aliases folded in) with a switch that includes it in search,
a text filter (Ctrl+F) and one language at a time. The widget page's sort
choices and letter groups are not carried (the prototype has none); its
EN / JP / ES / other chips are replaced by the language menu with a count
per language. Sources a search cannot use show "Add by link only" and no
switch; adult sources are switched off once and stay hidden until the
foot line's link shows them.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSourcesPage::test_lang_chip_toggle` | `test_sources_vm.py::test_one_language_at_a_time`, `test_language_choices_have_counts_and_all_first`, `tests/qml/test_sources_grid.py::test_the_language_menu_filters_and_focus_returns` |
| `pages/test_pages.py::TestSourcesPage::test_lang_of_classifies_domain` | `test_source_list.py::test_entries_know_the_library_adult_and_link_only_sources`, `test_matches_language_and_unknown`, `test_sources_vm.py::test_the_grid_lists_the_catalogue_without_adult_sources` |
| The widget page's sort choices and letter groups | not carried (prototype layout) |
| SO04, the grid, the filter, Ctrl+F and the language | `test_source_list.py::test_entries_collapse_aliases`, `test_matches_domain_alias_and_case`, `test_the_real_catalogue_builds`, `test_sources_vm.py::test_the_filter_waits_150_ms_and_matches_aliases`, `test_show_adult_appends_them_and_marks_them`, `test_the_hidden_count_follows_the_filter`, `test_a_language_only_adult_sources_have_goes_with_them`, `test_shown_text`, `test_empty_texts`, `test_clear_query_applies_at_once`, `test_the_catalogue_is_read_once`, `test_an_equal_filter_result_does_not_reset_the_model`, `tests/qml/test_sources_grid.py` (all) |
| SO05, a switch persists and changes what search sweeps | `test_source_list.py::test_on_means_any_domain_enabled`, `test_never_saved_selection_uses_the_default_set`, `test_no_adult_source_is_enabled_by_default`, `test_adult_sources_are_switched_off_once`, `test_a_failed_save_leaves_the_adult_flag_unset`, `test_sources_vm.py::test_switch_off_disables_every_domain_of_the_scraper`, `test_switch_on_enables_them_all`, `test_a_switch_changes_what_search_sweeps`, `test_a_failed_save_puts_the_switch_back_and_says_so`, `test_unsearchable_sources_cannot_be_switched`, `test_a_switch_updates_one_row_without_a_reset`, `test_the_tile_and_the_active_row_agree`, `test_the_summary_switches_use_the_page_switch`, `test_scraper_updates_vm.py::test_the_switches_use_the_page_switch`, `tests/qml/test_sources_grid.py::test_a_click_on_a_switch_changes_it_and_the_count_line`, `test_arrow_keys_and_space_work_in_the_grid` |

## S26

The Notifications page and the error details dialog. The page is not in
the prototype; it follows the Downloads history's look. Days are real days
("Today", "Yesterday", then the date) instead of the widget's "Earlier";
rows that were unread when the page was opened keep a tint for the visit;
the warning row's mark is the text "!". Selecting a row's message with the
mouse is not carried: the whole error is selectable in the details dialog.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestNotificationsPage::test_renders_empty` | `test_notifications_vm.py::test_empty_texts`, `test_without_a_controller_the_page_is_empty`, `tests/qml/test_notifications_page.py::test_buttons_are_present_only_when_they_apply`, `tests/qml/test_navigation.py` (the notifications heading) |
| `pages/test_pages.py::TestNotificationsPage::test_clear_all_wipes` | `test_notifications_vm.py::test_clear_all_asks_first`, `test_a_rejected_clear_changes_nothing`, `test_a_failing_clear_says_so`, `tests/qml/test_notifications_page.py::test_buttons_are_present_only_when_they_apply` |
| `pages/test_pages.py::TestNotificationsPage::test_filter_chip_active_state` | `test_notifications_vm.py::test_filters_use_the_store_buckets`, `test_unknown_filter_is_ignored`, `tests/qml/test_notifications_page.py::test_the_filter_changes_the_rows` |
| `pages/test_pages.py::TestNotificationsPage::test_error_details_open_from_the_row` | `test_notification_rows.py::test_details_only_when_the_error_says_more`, `test_notifications_vm.py::test_show_details_reads_the_full_text`, `test_launch_backend.py::test_the_notifications_page_is_made_at_start`, `tests/qml/test_notifications_page.py::test_details_opens_the_dialog` |
| `pages/test_pages.py::TestNotificationsPage::test_long_error_details_open_whole_from_side_file` | `test_notifications_vm.py::test_show_details_reads_the_full_text` (the store's side file, whole and gone) |
| `components/test_error_details.py::TestErrorDetailsDialog::test_shows_full_text_read_only_plain` | `tests/qml/test_error_details_dialog.py::test_the_dialog_shows_notice_summary_text_and_hint` |
| `components/test_error_details.py::TestErrorDetailsDialog::test_copy_puts_redacted_text_on_clipboard` | `test_error_details_vm.py::test_copy_puts_the_masked_text_on_the_clipboard_and_says_copied_for_a_while`, `tests/qml/test_error_details_dialog.py::test_copy_changes_its_label` |
| `components/test_error_details.py::TestErrorDetailsDialog::test_partial_details_say_so`, `test_custom_partial_notice` | `test_error_details_vm.py::test_incomplete_details_carry_the_notice` |
| `components/test_error_details.py::TestErrorDetailsDialog::test_summary_is_redacted`, `test_url_user_names_never_reach_state_dialog_or_clipboard` | `test_error_details_vm.py::test_text_and_summary_are_masked`, `test_copy_puts_the_masked_text_on_the_clipboard_and_says_copied_for_a_while` |
| `components/test_error_details.py::TestErrorDetailsDialog::test_close_button_has_accessible_name` | `tests/qml/test_error_details_dialog.py::test_the_dialog_shows_notice_summary_text_and_hint` (the close button's name), `test_tab_leaves_the_text_box` |
| NT01, the list by day, the filter, the mark, title and time | `test_notification_rows.py` (all), `test_notifications_vm.py::test_the_day_texts_move_at_midnight`, `test_status_texts`, `tests/qml/test_notifications_page.py::test_the_page_follows_the_history_look`, `test_an_unread_row_is_tinted`, `test_a_long_message_stops_at_three_lines` |
| NT02, mark all read; clear all with a question | `test_notifications_vm.py::test_opening_marks_read_and_tells_the_bell_but_keeps_the_tint`, `test_leaving_drops_the_tint`, `test_a_notification_arriving_while_shown_is_tinted_and_stays_unread`, `test_many_events_cost_one_refresh`, `test_events_do_nothing_while_the_page_is_not_current`, `test_mark_all_read_flushes_clears_the_tint_and_announces`, `test_a_failing_flush_is_logged_only`, `test_clear_all_asks_first`, `tests/qml/test_notifications_page.py::test_buttons_are_present_only_when_they_apply`, `test_the_bell_opens_the_page_and_back_returns` |
| NT03, an error row opens the full error, with Copy | `test_error_details_vm.py` (all), `tests/qml/test_error_details_dialog.py` (all), `tests/qml/test_notifications_page.py::test_details_opens_the_dialog`, `test_tab_order` |
| Selecting a row's message with the mouse | not carried (the details dialog's text is selectable) |
| The view-models' lifetime | `test_notifications_vm.py::test_a_closed_view_model_goes_with_its_last_reference`, `test_error_details_vm.py::test_a_dropped_view_model_goes_with_its_last_reference` |

## S27

The settings frame without a real tab yet: one draft for every tab, the
save bar, discard, reset to defaults after a question, the tab rail and the
row kinds every tab is written with. One draft for all tabs replaces the
widget page's widgets as the draft; a field the save refuses (the widget's
rule for the tracker IDs) is a rule for every field; values the widget
corrects silently are corrected the same way and said in the save toast.
The reset asks first; the "Settings" tab carries a dot while the draft is
not saved; Ctrl+S saves on the settings page. Tests of one tab's fields
come with that tab.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSettingsPage::test_renders`, `test_tab_switch_visibility` | `test_settings_vm.py::test_tabs_list_only_built_tabs_in_order`, `test_an_unbuilt_tab_falls_back_to_the_first`, `test_the_footer_belongs_to_tabs_with_fields`, `tests/qml/test_settings_frame.py::test_the_frame_follows_the_prototype`, `test_the_rail_takes_arrow_keys_and_tab_enters_the_panel` |
| `pages/test_pages.py::TestSettingsPage::test_save_writes_config` | `test_settings_fields.py::test_write_sets_every_field_then_saves_once`, `test_settings_vm.py::test_save_writes_runs_the_effects_of_changed_keys_only_and_toasts`, `tests/qml/test_settings_frame.py::test_the_save_button_is_dim_while_clean` |
| `pages/test_pages.py::TestSettingsPage::test_reset_clears_custom_hosts_and_refreshes_hint`, `test_reset_without_custom_hosts_keeps_plain_toast` | `test_settings_fields.py::test_reset_reports_cleared_probe_hosts`, `test_settings_vm.py::test_a_reset_that_cleared_the_probe_hosts_says_so`, `test_reset_asks_first` |
| `pages/test_pages.py::TestSettingsPage::test_reset_defaults_keeps_removed_mangadex_groups` | `test_settings_fields.py::test_reset_replaces_the_sections_and_keeps_the_blocked_groups` |
| `pages/test_pages.py::TestSettingsPage::test_malformed_flags_and_time_survive_reload`, `test_malformed_flags_and_time_survive_construction` | `test_settings_fields.py::test_load_types_values_by_kind`, `test_settings_vm.py::test_reload_keeps_the_users_changes_and_takes_the_rest` |
| The other `TestSettingsPage` tests (one tab's fields) | the slices of their tabs (S28 for General) |
| ST01, the tabs | `test_settings_vm.py::test_tabs_list_only_built_tabs_in_order`, `test_an_unbuilt_tab_falls_back_to_the_first`, `test_the_draft_survives_another_tab_and_another_page`, `tests/qml/test_settings_frame.py::test_the_rail_takes_arrow_keys_and_tab_enters_the_panel` |
| ST02, the save bar and unsaved changes | `test_settings_vm.py::test_the_draft_starts_clean`, `test_a_change_makes_it_dirty_and_changing_back_makes_it_clean`, `test_an_unknown_key_is_ignored`, `test_save_when_clean_does_nothing`, `test_a_refused_field_stops_the_save_opens_its_tab_and_asks_for_focus`, `test_changing_a_refused_field_clears_its_reason`, `test_notes_and_notices_make_a_long_warning_toast`, `test_a_failing_save_says_so_and_stays_dirty`, `test_a_failing_effect_is_logged_and_the_others_run`, `test_discard_returns_to_the_saved_values_and_toasts`, `test_the_shell_follows_dirty`, `test_settings_fields.py` (check, prepare, write, a failed save), `test_toasts.py::test_a_given_duration_replaces_the_computed_one`, `test_the_controller_passes_a_duration_on`, `tests/qml/test_settings_frame.py::test_typing_in_a_field_makes_the_footer_dirty_and_discard_puts_the_text_back`, `test_discard_is_present_only_while_dirty`, `test_a_refused_save_marks_the_row_and_focuses_its_field`, `test_the_settings_tab_shows_a_dot_while_dirty`, `test_ctrl_s_saves_on_the_settings_page_only` |
| ST03, reset to defaults | `test_settings_fields.py::test_reset_replaces_the_sections_and_keeps_the_blocked_groups`, `test_reset_reports_cleared_probe_hosts`, `test_a_failed_reset_restores_the_sections`, `test_settings_vm.py::test_reset_asks_first`, `test_a_reset_that_cleared_the_probe_hosts_says_so`, `test_a_rejected_or_failing_reset_changes_nothing` |
| ST30, dependent rows | `tests/qml/test_settings_frame.py::test_a_child_row_is_indented_and_follows_its_parent`, `test_settings_fields.py::test_a_field_that_does_not_apply_is_not_written` |
| ST31, accessible names of fields | `tests/qml/test_settings_frame.py::test_fields_carry_their_labels_as_accessible_names` |
| The row kinds and wrapping | `tests/qml/test_settings_frame.py::test_each_row_kind_follows_the_prototype`, `test_controls_wrap_under_the_label_when_narrow` |
| The view-model's lifetime | `test_settings_vm.py::test_a_closed_view_model_goes_with_its_last_reference` |

## S28

The General tab: the theme cards (switched at once, outside the draft),
the download format with the image types under "Images", the download
directory with Browse and its check, concurrent downloads, the MangaDex
data saver and the file name template with its variables and preview.
The native pickers sit behind one module the tests replace. The theme
picker's widget tests are in `components/test_components.py::TestThemePicker`
and `test_accessibility_names.py`.

| Widget test or row | Qt Quick tests |
|---|---|
| `components/test_components.py::TestThemePicker`, `test_accessibility_names.py::test_theme_cards_are_named_with_selected_state` | `tests/qml/test_settings_general.py::test_a_theme_card_switches_the_theme_at_once_and_marks_itself`, `test_the_theme_is_not_part_of_the_draft` |
| `pages/test_pages.py::TestSettingsPage::test_save_kindle_with_unsupported_format_warns`, `test_save_without_kindle_format_conflict_reports_success` | `test_settings_general.py::test_kindle_notice_only_for_email_delivery_and_refused_formats`, `test_settings_general_vm.py::test_the_format_note_and_the_save_notice_for_kindle_delivery` |
| `pages/test_pages.py::TestSettingsPage::test_template_preview_substitutes`, `test_long_template_stays_in_column` | `test_settings_general.py::test_preview_uses_the_sample_and_the_format`, `test_preview_of_a_template_that_cannot_be_formatted_shows_it_raw`, `test_settings_general_vm.py::test_the_preview_follows_template_and_format`, `tests/qml/test_settings_general.py::test_the_preview_changes_while_typing`, `test_the_tab_follows_the_prototype` |
| `pages/test_pages.py::TestSettingsPage::test_concurrent_slider_jumps_to_click`, `test_concurrent_slider_save_reaches_the_live_worker` | `test_settings_general_vm.py::test_save_pushes_concurrency_to_the_worker_only_when_it_changed`, `tests/qml/test_settings_general.py::test_the_slider_shows_its_value_and_takes_arrow_keys` |
| `pages/test_pages.py::TestSettingsPage::test_save_writes_config` (the General values) | `test_settings_general_vm.py::test_save_writes_the_five_values`, `test_settings_general.py::test_fields_load_from_the_config` |
| ST04, theme cards; MO08, the card preview | `tests/qml/test_settings_general.py::test_the_tab_follows_the_prototype`, `test_a_theme_card_switches_the_theme_at_once_and_marks_itself`, `test_the_theme_is_not_part_of_the_draft`, `test_tab_order_of_the_general_tab` |
| ST05, download directory, Browse, validation | `test_settings_general.py::test_directory_problem`, `test_normalise_directory_expands_the_home_mark`, `test_settings_general_vm.py::test_browse_drafts_the_chosen_folder`, `test_a_cancelled_browse_changes_nothing`, `test_the_directory_hint_shows_while_the_folder_differs`, `test_an_empty_directory_refuses_the_save`, `platform/test_pickers.py` (all), `tests/qml/test_settings_general.py::test_browse_fills_the_field` |
| ST06, output format | `test_settings_general_vm.py::test_format_choice_groups_the_image_types`, `test_choosing_images_takes_the_last_image_type`, `tests/qml/test_settings_general.py::test_images_shows_the_image_types_and_another_format_hides_them`, `tests/qml/test_selection_controls.py::test_segmented_wraps_when_narrower_and_takes_a_track_padding` |
| ST07, MangaDex data saver | `test_settings_general_vm.py::test_save_writes_the_five_values`, `tests/qml/test_settings_general.py::test_tab_order_of_the_general_tab` |
| ST08, concurrent downloads | `test_settings_general.py::test_fields_load_from_the_config`, `test_settings_general_vm.py::test_save_pushes_concurrency_to_the_worker_only_when_it_changed`, `tests/qml/test_settings_general.py::test_the_slider_shows_its_value_and_takes_arrow_keys` |
| ST09, file naming and variables; MO07, the preview | `test_settings_general.py::test_normalise_template`, `test_preview_uses_the_sample_and_the_format`, `test_settings_general_vm.py::test_a_replaced_template_is_said_in_the_toast_and_shown_in_the_field`, `tests/qml/test_settings_general.py::test_a_variable_is_inserted_at_the_cursor`, `test_the_preview_changes_while_typing` |
| The real page replaces the placeholder | `tests/qml/test_settings_general.py::test_the_settings_tab_opens_the_real_page`, `tests/qml/test_navigation.py::test_each_destination_shows_its_page`, `test_launch_backend.py::test_the_settings_draft_is_made_at_start`, `test_settings_general_vm.py::test_general_is_the_first_built_tab` |
| The view-models' lifetime | `test_settings_general_vm.py::test_a_closed_settings_page_and_its_general_tab_go_with_the_last_reference` |

## S29

The Kindle & email tab: the delivery mode with the Kindle scope (written
only for email delivery), the Kindle and sender addresses, the app
password (never published; empty keeps the stored one), deleting after
sending, the "Mail server" card, and Check login and Send test PDF in the
background with the values as typed. Ports, refused ranges and an empty
server for email delivery refuse the save on their row, where the widget
replaced a bad port silently. The widget's email tests are in
`pages/test_pages.py::TestSettingsPage`.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSettingsPage::test_save_password_without_keyring_warns_with_path`, `test_save_password_in_keyring_reports_success` | `test_settings_kindle_vm.py::test_the_plaintext_notice_follows_a_config_stored_password_once`, `test_settings_kindle.py::test_a_typed_password_is_stored`, `test_an_empty_password_keeps_the_stored_one`, `test_a_failed_save_after_the_password_keeps_it_stored` |
| `pages/test_pages.py::TestSettingsPage::test_kindle_scope_is_asked_only_for_email`, `test_turning_email_on_saves_selected_scope`, `test_every_manga_choice_is_saved`, `test_local_save_leaves_scope_unset`, `test_email_config_shows_its_scope` | `test_settings_kindle.py::test_fields_load_from_the_config`, `test_the_scope_is_written_only_for_email_delivery`, `test_settings_kindle_vm.py::test_save_writes_the_tab_and_the_scope_only_for_email`, `tests/qml/test_settings_kindle.py::test_send_to_kindle_shows_the_rows_and_save_to_disk_hides_them` |
| `pages/test_pages.py::TestSettingsPage::test_smtp_test_uses_typed_password_without_override`, `test_check_login_on_port_465_uses_implicit_tls`, `test_check_login_sends_nothing`, `test_send_test_pdf_uses_typed_settings` | `test_settings_kindle.py::test_test_inputs_take_the_values_as_typed`, `test_settings_kindle_vm.py::test_check_login_uses_the_typed_values_and_reports`, `test_send_test_needs_the_kindle_address_and_asks_for_focus` |
| `pages/test_pages.py::TestSettingsPage::test_send_test_pdf_uses_active_override`, `test_smtp_test_uses_active_override`, `test_smtp_test_reports_unusable_override` | `test_settings_kindle.py::test_the_environment_password_wins_and_is_named`, `test_an_unusable_variable_is_a_problem`, `test_settings_kindle_vm.py::test_password_hints`, `test_labels_while_running` |
| `pages/test_pages.py::TestSettingsPage::test_send_test_pdf_needs_kindle_email` | `test_settings_kindle.py::test_test_inputs_order_of_problems`, `test_settings_kindle_vm.py::test_send_test_needs_the_kindle_address_and_asks_for_focus`, `test_a_missing_password_asks_for_its_field` |
| `pages/test_pages.py::TestSettingsPage::test_send_test_pdf_failure_is_redacted_and_reenables`, `test_smtp_test_failure_keeps_full_redacted_detail`, `test_error_toast_short_with_full_redacted_notification` | `test_settings_kindle.py::test_result_texts`, `test_no_text_built_here_contains_the_password`, `test_settings_kindle_vm.py::test_a_failure_toasts_shortly_and_notifies_in_full`, `test_an_accepted_test_pdf_adds_the_kindle_notification` |
| `pages/test_pages.py::TestSettingsPage::test_smtp_test_uses_configured_timeout_and_reports_timeout` | `test_settings_kindle.py::test_test_inputs_take_the_values_as_typed`, `test_result_texts`, `test_settings_kindle_vm.py::test_a_failure_toasts_shortly_and_notifies_in_full` |
| `pages/test_pages.py::TestSettingsPage::test_email_test_updates_label_on_gui_thread` | `test_settings_kindle_vm.py::test_labels_while_running`, `test_one_test_at_a_time`, `test_a_late_answer_after_close_is_dropped`, `tests/qml/test_settings_kindle.py::test_a_test_result_shows_in_the_row_in_its_tone` |
| `pages/test_pages.py::TestSettingsPage::test_email_test_hint_is_not_clipped`, `test_email_test_hint_shrinks_when_widened`, `test_email_tab_fits_minimum_window_width` | `tests/qml/test_settings_kindle.py::test_the_tab_follows_the_prototype`, `tests/qml/test_settings_frame.py::test_controls_wrap_under_the_label_when_narrow` |
| ST10, delivery mode and Kindle scope | `test_settings_kindle_vm.py::test_local_delivery_hides_the_rest`, `test_the_format_note_of_the_general_tab_follows_the_drafted_mode`, `tests/qml/test_settings_kindle.py::test_send_to_kindle_shows_the_rows_and_save_to_disk_hides_them` |
| ST11, addresses, app password, delete after sending | `test_settings_kindle.py::test_addresses_and_server_are_stripped`, `test_settings_kindle_vm.py::test_the_password_text_is_not_in_the_published_values`, `tests/qml/test_settings_kindle.py::test_the_password_field_hides_its_text_and_starts_empty` |
| ST12, mail server, port, encryption, timeout, largest email | `test_settings_kindle.py::test_port_timeout_and_size_ranges_refuse_the_save`, `test_an_empty_server_is_refused_only_for_email_delivery`, `tests/qml/test_settings_kindle.py::test_a_refused_port_marks_its_row` |
| ST13, Check login and Send test PDF | `test_settings_kindle_vm.py::test_check_login_uses_the_typed_values_and_reports`, `test_changing_a_value_clears_the_result_but_not_a_running_text`, `tests/qml/test_settings_kindle.py::test_a_test_result_shows_in_the_row_in_its_tone`, `test_tab_order_of_the_kindle_tab` |
| The view-models' lifetime | `test_settings_kindle_vm.py::test_a_closed_settings_page_and_its_kindle_tab_go_with_the_last_reference` |

## S30

The Reader tab: the six reader defaults under the keys the reader's "Use
as default" writes, shown as what applies today to a series with nothing
of its own; the reader background (drafted, stored with the theme in the
desktop settings store, set back by a reset); reading online, the click
zones, prefetching and removing a chapter after reading it. New defaults
apply from the next chapter opened. The widget's prefetch and
remove-after-reading tests are in `pages/test_pages.py::TestSettingsPage`.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSettingsPage` prefetch and remove-after-reading tests | `test_settings_reader.py::test_click_zones_prefetch_and_remove_write_their_keys`, `test_settings_reader_vm.py::test_the_remove_hint_names_the_trash` |
| ST14, reader defaults | `test_settings_reader.py::test_defaults_show_what_applies_today`, `test_saving_writes_the_keys_use_as_default_writes`, `test_a_series_with_its_own_values_keeps_them`, `test_choices_and_labels`, `test_settings_reader_vm.py::test_the_choices_reach_qml`, `tests/qml/test_settings_reader.py::test_the_tab_follows_the_prototype` |
| ST15, click zones, prefetch, remove after reading | `test_settings_reader.py::test_click_zones_prefetch_and_remove_write_their_keys`, `test_settings_reader_vm.py::test_the_remove_hint_names_the_trash`, `tests/qml/test_settings_reader.py::test_tab_order_of_the_reader_tab` |
| ST16, reader background | `test_appearance.py::test_reader_background_defaults_to_theme_and_ignores_unknown_stored_values`, `test_set_reader_background_stores_and_emits_once`, `test_settings_reader.py::test_the_background_goes_to_the_appearance_not_the_config`, `test_settings_reader_vm.py::test_reader_background_is_drafted_and_stored_outside_the_config`, `test_discard_leaves_the_reader_background_alone`, `test_reset_sets_the_reader_background_back`, `test_the_reader_follows_always_dark`, `tests/qml/test_settings_reader.py::test_a_choice_makes_the_footer_dirty_and_save_keeps_it`, `tests/qml/test_reader_open.py::test_always_dark_gives_the_reader_the_dark_palette_in_the_light_theme` |
| ST17, read online without downloading | `test_settings_reader_vm.py::test_read_online_saves_and_publishes_the_event_only_when_it_changed` |
| The rail order | `test_settings_reader_vm.py::test_the_rail_order_follows_the_design`, `test_launch_backend.py::test_the_settings_draft_is_made_at_start` |
| The view-models' lifetime | `test_settings_reader_vm.py::test_a_closed_settings_page_and_its_reader_tab_go_with_the_last_reference` |

## S31

The Advanced tab: the "Scraper updates" row with the count, the status
and the buttons of the Sources page; "Check now"; the daily check, which
saving installs, moves or removes in the system scheduler, or keeps as an
in-app daily check on the packaged build and in containers; the
"System schedule" row with Status and Remove; the connection check, the
MangaDex cover fallback and the chapter counts in search; partial
chapters and the command after each download. The widget's "Install"
button is replaced by the switch and Save. The widget's scheduled-check,
network, partial and post-processing tests are in
`pages/test_pages.py::TestSettingsPage`; the crontab and Task Scheduler
command lines stay covered by `tests/unit/test_cron.py`, whose functions
the tab calls unchanged.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSettingsPage` scheduling tests (`test_scheduling_controls_enabled_when_supported`, `test_frozen_build_*`, `test_install_cron_*`, `test_cron_*`) | `test_settings_advanced_vm.py::test_saving_enabled_installs_the_schedule_with_the_time_and_folders`, `test_a_failed_install_puts_the_switch_back_and_says_so`, `test_an_unmanaged_line_gives_the_warning`, `test_saving_disabled_removes_a_schedule_that_was_on`, `test_on_the_packaged_build_nothing_is_installed_and_the_daily_check_is_rescheduled`, `test_remove_when_none_is_found_or_it_fails`, `tests/unit/test_cron.py` (the command lines) |
| `pages/test_pages.py::TestSettingsPage` network tests (`test_network_privacy_*`, `test_turning_network_check_off_clears_offline`, `test_network_hint_names_probe_hosts`, `test_reset_turns_search_chapter_counts_back_on`) | `test_settings_advanced.py::test_fields_load_from_the_config`, `test_network_hint`, `test_settings_advanced_vm.py::test_the_network_switch_is_applied_after_the_save` |
| `pages/test_pages.py::TestSettingsPage` partial and post-processing tests (`test_partial_*`, `test_save_writes_post_processing_settings`, `test_reset_defaults_updates_partial_controls`) | `test_settings_advanced.py::test_threshold_range`, `test_an_empty_command_refuses_the_save_only_while_enabled`, `test_settings_advanced_vm.py::test_partial_and_command_keys_are_written`, `tests/qml/test_settings_advanced.py::test_child_rows_follow_their_switches` |
| ST18, scheduled checks | `test_daily_check.py` (all), `test_settings_advanced.py::test_a_bad_time_refuses_the_save_only_while_enabled`, `test_the_time_is_written_as_hh_mm`, `test_schedule_hints`, `test_schedule_texts`, `test_settings_advanced_vm.py::test_saving_enabled_installs_the_schedule_with_the_time_and_folders`, `test_saving_while_it_was_off_does_not_call_remove`, `test_a_new_time_installs_again`, `test_status_sets_text_tone_and_can_remove`, `test_one_schedule_call_at_a_time`, `test_a_raising_status_call_reads_as_unreadable`, `test_remove_clears_the_setting_and_reloads_the_draft`, `test_reset_removes_an_installed_schedule`, `test_a_late_answer_after_close_is_dropped`, `tests/qml/test_settings_advanced.py::test_the_schedule_row_shows_a_result_and_remove`, `test_a_bad_time_marks_its_row` |
| The widget's "Install" button | Replaced by the "Enable daily auto-check" switch and Save: `test_settings_advanced_vm.py::test_saving_enabled_installs_the_schedule_with_the_time_and_folders` |
| ST19, Check now | `test_settings_advanced_vm.py::test_check_now_calls_the_shell_and_the_label_follows` |
| ST20, connection check, covers on MangaDex, chapter counts in search | `test_settings_advanced.py::test_fields_load_from_the_config`, `test_network_hint`, `test_settings_advanced_vm.py::test_the_network_switch_is_applied_after_the_save`, `test_partial_and_command_keys_are_written` |
| ST21, partial chapters | `test_settings_advanced.py::test_fields_load_from_the_config`, `test_threshold_range`, `test_settings_advanced_vm.py::test_partial_and_command_keys_are_written`, `tests/qml/test_settings_advanced.py::test_child_rows_follow_their_switches` |
| ST22, command after each download | `test_settings_advanced.py::test_an_empty_command_refuses_the_save_only_while_enabled`, `test_settings_advanced_vm.py::test_partial_and_command_keys_are_written`, `tests/qml/test_settings_advanced.py::test_child_rows_follow_their_switches` |
| ST28, the scraper updates row of Advanced | `test_settings_advanced_vm.py::test_scraper_count_uses_the_catalogue`, `tests/qml/test_settings_advanced.py::test_the_scraper_row_shows_the_buttons_of_its_state` |
| The tab's layout and focus order | `tests/qml/test_settings_advanced.py::test_the_tab_follows_the_prototype`, `test_tab_order_of_the_advanced_tab` |
| The rail order and the daily check at start | `test_settings_reader_vm.py::test_the_rail_order_follows_the_design`, `test_launch_backend.py::test_the_settings_draft_is_made_at_start` |
| The view-models' lifetime | `test_settings_advanced_vm.py::test_a_closed_settings_page_and_its_advanced_tab_go_with_the_last_reference` |

## S39

The reload contract: after the config and the state were changed in
place as a whole (a backup import), `controller.reload` closes open
dialogs and Undo offers, then each registered view and cache reads them
again in order, then publishes `library_updated` with
`{"action": "reload"}`; a view that was refreshed skips that event.

Not carried, by decision: replacing the `Config` and `State` objects by
new ones read from disk (the widget window's `reload_data`). Nothing in
the widget application calls it; the import writes into the objects in
use. Its tests in `tests/unit/gui/test_app_state_flush.py` and
`tests/unit/gui/pages/test_reader_view_options.py` have no Qt Quick
counterpart for that reason.

| Widget test or row | Qt Quick tests |
|---|---|
| SH25, everything shown follows the data after a backup import | `test_reload.py` (all), `test_reload_views.py` (all), `test_launch_backend.py::test_every_service_that_reloads_is_registered`, `tests/qml/test_reload.py` (all) |
| `test_app_state_flush.py::TestReload` (both), `TestPeriodicSave::test_a_tick_after_a_reload_saves_the_new_state` | Not carried (see above) |
| `pages/test_reader_view_options.py::TestPendingSaveOnClose::test_reload_keeps_the_objects_while_a_write_hangs`, `test_reload_writes_the_waiting_choice_first`, `test_reload_keeps_the_config_when_the_write_fails` | Not carried (see above) |

## S32

The "Data" section of the Advanced tab and the browser components
installer: the library backup (Export, Import (merge), Import (replace),
the file checked before anything changes, a replace asked about first,
the write held back while the trackers work, every view refreshed
through `controller.reload`), the cache of covers and online pages with
its size limit and Clear cache, the browser components with the
installer dialog (step, bar, details, Cancel, the result kept in the
notifications) and the logs folder. The widget's streaming install
function (`_install_playwright_browsers_stream`) and its strategies are
used unchanged, so `TestStreamingInstaller`, `TestCheckPlaywrightBrowsers`
and `TestResolveInstallStrategies` keep covering them
(`tests/unit/gui/test_playwright_install.py`).

| Widget test or row | Qt Quick tests |
|---|---|
| ST23, library backup: `pages/test_pages.py::TestSettingsPage::test_import_accepts_versioned_backup`, `test_import_merge_deduplicates_titles_within_backup`, `test_import_merge_preserves_existing_manga_state`, `test_import_merge_keeps_added_title_state_apart_from_orphan`, `test_import_keeps_links_and_drops_remote_snapshots`, `test_export_omits_remote_snapshots` | `test_backup_io.py` (all), `test_settings_data_vm.py::test_export_asks_for_a_file_and_toasts_the_count`, `test_a_cancelled_export_picker_does_nothing`, `test_a_failed_export_notifies`, `test_import_merge_reads_writes_reloads_and_toasts`, `test_import_replace_asks_first_with_both_counts`, `test_a_rejected_replace_writes_nothing`, `test_one_backup_action_at_a_time`, `test_nothing_to_import_says_so` |
| ST23, files that are not a backup: `pages/test_pages.py::TestSettingsPage::test_import_rejects_versionless_backup`, `test_import_rejects_newer_backup_version`, `test_import_rejects_malformed_tracker_links` | `test_backup_io.py::test_read_backup_problems`, `test_read_backup_drops_remote_snapshots`, `test_settings_data_vm.py::test_a_bad_file_never_reaches_the_question` |
| ST23, the import beside tracker work: `pages/test_settings_trackers.py::test_import_waits_for_tracker_work_and_reset_leaves_trackers` (the import part; the reset part stays with the tracker tests) | `test_settings_data_vm.py::test_import_waits_for_a_running_tracker_sync`, `test_cancel_ends_the_wait_and_resumes_the_trackers`, `test_resume_is_called_on_every_path`, `tests/qml/test_settings_data.py::test_a_running_backup_shows_its_status_in_place_of_the_buttons` |
| ST24, cover cache: `pages/test_settings_cover_cache.py::test_limit_is_shown_saved_and_applied`, `test_reset_restores_the_limit_and_clear_empties_the_cache` | `test_settings_advanced.py::test_the_cache_limit_loads_held_to_its_range_and_refuses_out_of_range`, `test_settings_data_vm.py::test_cache_value_texts`, `test_the_cache_value_counts_covers_and_online_pages`, `test_clear_cache_asks_clears_both_and_measures_again`, `test_a_cancelled_clear_keeps_the_cache`, `test_a_failed_clear_says_so_and_measures_again`, `test_the_cache_limit_is_drafted_refused_out_of_range_and_applied_after_the_save`, `seams/test_read_online_cache.py` (all) |
| ST25, browser components: `components/test_firefox_install_dialog.py::TestParsePercent`, `TestDialogConstruction` | `test_browser_install.py` (all), `test_browser_install_vm.py` (all), `test_settings_data_vm.py::test_shown_measures_and_probes_once`, `test_install_opens_the_installer`, `tests/qml/test_browser_install_dialog.py` (all), `tests/qml/test_settings_data.py::test_install_opens_the_dialog` |
| `components/test_firefox_install_dialog.py::TestStreamingInstaller`, `TestCheckPlaywrightBrowsers`, `TestResolveInstallStrategies` | Unchanged functions, covered by those tests |
| ST26, logs folder | `test_settings_data_vm.py::test_open_logs_toasts_either_way` |
| The section's layout and focus order | `tests/qml/test_settings_data.py::test_the_section_follows_the_prototype`, `test_tab_order_of_the_data_section`, `tests/qml/test_settings_advanced.py::test_tab_order_of_the_advanced_tab` |
| The section's lifetime | `test_settings_data_vm.py::test_a_closed_section_does_nothing` |

## S33

The About tab: the version, the diagnostics for bug reports (the
details behind "Show details", Copy diagnostics with "Collecting…" while
the shared checks run and "Copied" for 1500 ms), the download folder and
the settings file (selectable, with Open folder, never in the copied
text), the scraper updates row of the Advanced tab and the license. The
slow checks are the browser installer's probe, run once and shared. The
widget's diagnostics table is the list behind "Show details"; its
disabled Copy button is replaced by the "Collecting…" state.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_pages.py::TestSettingsPage::test_about_tab_is_listed_and_switches` | `test_settings_about_vm.py::test_about_is_a_tab_without_a_footer`, `test_the_rail_order_ends_with_about`, `test_settings_reader_vm.py::test_the_rail_order_follows_the_design`, `test_launch_backend.py::test_the_settings_draft_is_made_at_start` |
| `pages/test_pages.py::TestSettingsPage::test_about_checks_wait_for_first_visit`, `test_about_rows_fill_in_from_background_checks` | `test_settings_about_vm.py::test_rows_say_checking_until_the_probe_is_in`, `test_shown_reads_the_basics_once_and_asks_for_the_probe_once`, `test_checks_already_in_are_taken_without_asking`, `test_browser_install_vm.py` (the probe) |
| `pages/test_pages.py::TestSettingsPage::test_copy_diagnostics_puts_summary_on_clipboard` | `test_settings_about_vm.py::test_copy_after_the_checks_copies_the_formatted_text_and_says_copied_for_a_while`, `tests/qml/test_settings_about.py::test_copy_changes_its_label_without_moving_the_row` |
| `pages/test_pages.py::TestSettingsPage::test_copy_diagnostics_waits_for_pending_checks` | `test_settings_about_vm.py::test_copy_before_the_checks_collects_then_copies_once` |
| `pages/test_pages.py::TestSettingsPage::test_copy_diagnostics_available_after_failed_checks` | `test_settings_about_vm.py::test_a_failed_probe_reads_as_no_keyring_and_a_browser_error` |
| `test_first_run.py::TestAboutShowsTheDownloadFolder::test_folder_is_shown_and_not_copied` | `test_settings_about_vm.py::test_the_copied_text_holds_no_folder_path`, `test_the_paths_are_read_again_when_shown`, `tests/qml/test_settings_about.py::test_the_paths_can_be_selected_and_are_read_only` |
| ST27, the download folder and the settings file with Open folder | `test_settings_about_vm.py::test_open_downloads_and_open_config_folder`, `test_the_download_folder_follows_a_saved_change_and_a_reload` |
| ST27, version, details and license | `test_settings_about_vm.py::test_version_text_and_license`, `test_details_toggle`, `tests/qml/test_settings_about.py::test_show_details_lists_the_rows_and_hide_removes_them` |
| ST28, the scraper updates row of About | `tests/qml/test_settings_about.py::test_the_scraper_row_is_the_same_as_in_advanced` |
| The tab's layout and focus order | `tests/qml/test_settings_about.py::test_the_tab_follows_the_prototype`, `test_tab_order_of_the_about_tab` |
| The view-model's lifetime | `test_settings_about_vm.py::test_close_stops_the_timer_and_drops_a_late_probe`, `test_close_stops_a_running_copied_timer` |

## S34

The Trackers tab and the tracker dialog: the account rows with their
states and buttons, automatic sending, Advanced (the client IDs with
their notes and "How to get a client ID", the redirect address with
Copy), and one dialog for setup, sign-in, switch, disconnect and their
outcomes. The service's request results reach the dialog through the
request router. The widget's separate connect and disconnect dialogs
are one dialog whose body follows the step.

| Widget test or row | Qt Quick tests |
|---|---|
| `test_tracker_accounts.py::test_status_runs_on_the_tracker_thread_and_one_waits_at_most` (the page side) | `test_trackers_vm.py::test_the_status_is_asked_while_the_tab_is_shown`, `test_only_the_latest_status_answer_is_applied`, `test_account_changes_ask_again_only_while_shown` |
| `test_tracker_accounts.py::test_every_sentence_of_the_tab_and_the_dialogs` | `test_trackers_vm.py` (rows), `test_tracker_connect.py` (every step's sentences) |
| `test_tracker_accounts.py::test_one_sign_in_at_a_time` (the page side) | `test_trackers_vm.py::test_connect_opens_one_tracker_dialog`, `test_another_sign_in_in_progress_is_a_toast` |
| `test_tracker_accounts.py::test_another_account_is_asked_about_and_only_a_confirm_saves_it` (the dialog side) | `test_tracker_connect.py::test_anilist_opens_its_page_and_takes_the_token`, `tests/qml/test_tracker_dialog.py::test_confirm_saving_and_connected` |
| `test_tracker_accounts.py::test_the_paste_form_closes_the_port_and_checks_the_state_first` (the dialog side) | `test_tracker_connect.py::test_myanimelist_can_take_the_address_instead`, `test_a_busy_port_falls_back_to_pasting` |
| `test_tracker_accounts.py::test_a_cancel_before_the_save_stores_nothing_and_after_it_lets_it_finish` (the dialog side) | `test_trackers_vm.py::test_a_closed_dialog_before_its_save_leaves_no_toast`, `test_a_save_that_outlives_its_dialog_ends_in_a_toast`, `tests/qml/test_tracker_dialog.py::test_cancel_closes_and_cancels_the_request` |
| `test_tracker_accounts.py::test_the_page_and_the_app_tell_a_save_outcome_after_the_dialog_closed` | `test_trackers_vm.py::test_a_save_that_outlives_its_dialog_ends_in_a_toast`, `test_a_failed_save_after_closing_is_an_error_toast` |
| `test_tracker_accounts.py::test_no_secret_or_account_detail_reaches_events_logs_or_reprs` (the front-end side) | `test_tracker_connect.py::test_pasted_text_is_kept_nowhere`, `test_tracker_requests.py::test_a_failing_receiver_is_logged_without_its_text` |
| `test_tracker_accounts.py::test_disconnect_removes_tokens_then_state_and_keeps_links` (the dialog side) | `test_tracker_connect.py::test_disconnect_with_links_offers_to_remove_them`, `test_disconnect_without_links_has_no_checkbox`, `test_a_failed_disconnect_asks_again`, `tests/qml/test_tracker_dialog.py::test_the_disconnect_step` |
| The other `test_tracker_accounts.py` tests | The service, unchanged; covered by those tests |
| TR02, ST29, the fields: automatic sending and the client IDs | `test_settings_trackers.py` (all) |
| D5, D6, D7, setup and the bad redirect address | `test_tracker_connect.py::test_without_a_client_id_a_connect_starts_on_setup`, `test_an_unsaved_edit_of_the_id_starts_on_setup_with_it`, `test_saving_the_id_saves_it_alone_and_goes_on`, `test_a_bad_redirect_address_blocks_myanimelist`, `tests/qml/test_tracker_dialog.py::test_saving_the_id_goes_on_to_intro`, `test_a_bad_redirect_address_is_blocked` |
| D14, Advanced | `test_trackers_vm.py::test_an_unusable_saved_id_opens_advanced`, `test_a_bad_redirect_address_opens_advanced`, `test_a_client_id_error_opens_advanced`, `tests/qml/test_settings_trackers.py::test_advanced_opens_on_a_press_and_on_space` |
| The request router | `test_tracker_requests.py` (all) |
| The tab's layout, the dialog's place and focus | `tests/qml/test_settings_trackers.py::test_the_tab_follows_the_prototype`, `tests/qml/test_tracker_dialog.py::test_the_panel_follows_the_prototype` and the focus checks of its step tests |
| The view-model's lifetime | `test_trackers_vm.py::test_close_stops_following`, `test_a_deleted_view_model_ignores_events` |

## S35

Sync now in the tracker dialog: the row on the Trackers tab while a
tracker is connected, the read, the review (raise, send, held updates
with their own ticks, notes, what Apply will do), Apply and Stop, the
results, out-of-date and failed reads, Read again, and a sync closed
during its apply told by one notification and one toast. The widget's
disabled Sync now button (no connection, busy) is a row present only
with a connection and a toast when another tracker action runs.

| Widget test or row | Qt Quick tests |
|---|---|
| `components/test_tracker_sync_dialog.py::test_from_the_tab_by_keyboard_to_a_review_where_enter_applies_nothing` | `test_tracker_sync.py::test_sync_now_reads_every_connected_tracker`, `test_a_read_shows_the_review`, `tests/qml/test_tracker_sync_dialog.py::test_the_sync_now_row_needs_a_connected_tracker`, `test_enter_on_a_tick_toggles_and_never_applies` |
| `components/test_tracker_sync_dialog.py::test_unticking_a_section_takes_its_dependent_rows_out` | `test_tracker_sync.py::test_without_the_raise_its_dependants_wait`, `test_nothing_selected`, `tests/qml/test_tracker_sync_dialog.py::test_the_review_ticks_and_held_rows` |
| `components/test_tracker_sync_dialog.py::test_a_held_last_chapter_is_whole_and_only_a_ticked_one_is_sent` | `test_tracker_sync.py::test_a_read_shows_the_review`, `test_apply_passes_the_flags_and_exactly_the_ticked_keys`, `test_apply_with_the_send_off` |
| `components/test_tracker_sync_dialog.py::test_stop_during_the_apply_says_what_stays` | `test_tracker_sync.py::test_stop`, `test_the_results` |
| `components/test_tracker_sync_dialog.py::test_an_outdated_read_changes_nothing_and_a_closed_apply_is_told` | `test_tracker_sync.py::test_an_out_of_date_read`, `test_closing_during_an_apply_tells_its_outcome_once` |
| `components/test_tracker_sync_dialog.py::test_a_long_read_fits_the_smallest_window` | `tests/qml/test_tracker_sync_dialog.py::test_a_long_list_scrolls_inside_six_rows` (the dialog's body scrolls by itself) |
| `test_tracker_sync_requests.py::test_a_sync_job_gives_no_series_notice_and_a_closed_one_gives_one` | `test_tracker_sync.py::test_closing_before_an_apply_stores_nothing`, `test_closing_during_an_apply_tells_its_outcome_once` |
| `test_tracker_sync_requests.py::test_a_failed_apply_is_told_as_unfinished_also_after_its_dialog_closed` | `test_tracker_sync.py::test_a_failed_apply_after_closing_is_told_as_unfinished`, `test_a_failed_read_and_a_failed_apply` |
| The other `test_tracker_sync_requests.py` tests | The service, unchanged; covered by those tests |
| D7, D10, the busy toast, the empty reads | `test_tracker_sync.py::test_sync_now_while_another_action_runs_is_a_toast`, `test_an_empty_read_and_a_read_of_nothing`, `test_the_duration_shows_only_over_a_minute`, `tests/qml/test_tracker_sync_dialog.py::test_the_footer_of_the_other_steps` |
| D2, the dialog's width and footer | `tests/qml/test_tracker_sync_dialog.py::test_the_width_and_the_footer_of_each_step`, `test_a_sync_step_is_wide_and_a_connect_step_is_not` |
| D9 and the lifetime | `test_tracker_sync.py::test_after_any_close_the_status_is_asked_again`, `test_nothing_follows_the_router_after_close` |

## S36

The series page's Trackers card and the tracker dialog's link steps:
both trackers with their stored state and one button each, linking by
id or page address with the replace question and every refusal,
unlinking after the question, closing while a job waits, Sync now and
Connect from the series card, "Last synced", and the tracker pages. The
widget's block of separate Link, Open page and Unlink buttons is one
"Link" or "Manage" button per tracker; the list of matching entries is
the `tracker_matches` seam over the tracker service's search, whose picks
go to the link job with the entry's id.

| Widget test or row | Qt Quick tests |
|---|---|
| `pages/test_detail_trackers.py::test_the_block_shows_what_is_stored_and_asks_no_tracker` | `test_tracker_links.py::test_not_linked_rows`, `test_linked_but_not_connected`, `test_needs_a_new_sign_in`, `test_linked_rows`, `test_retrying_and_damaged_rows`, `tests/qml/test_detail_trackers_card.py::test_the_card_sits_between_sources_and_the_actions` |
| `pages/test_detail_trackers.py::test_link_by_keyboard_offline` | `test_tracker_links.py::test_link_sends_the_text_and_shows_the_card`, `tests/qml/test_tracker_link_steps.py::test_link_and_enter_send_the_text_once`, `tests/qml/test_detail_trackers_card.py::test_the_focus_returns_to_the_pressed_button` |
| `pages/test_detail_trackers.py::test_unlink_asks_and_open_page_hands_over_the_built_address` | `test_tracker_links.py::test_unlink_asks_with_the_waiting_update`, `test_unlink_without_a_connection_closes`, `test_open_site_opens_the_stored_page`, `tests/qml/test_tracker_link_steps.py::test_the_card_without_a_connection` |
| `pages/test_detail_trackers.py::test_a_link_waits_for_a_drain_and_nothing_outlives_its_dialog` | `test_tracker_links.py::test_link_while_the_service_is_busy_says_it_waits`, `test_close_while_the_request_waits_cancels_it`, `test_close_leaves_the_bus`, `test_a_deleted_flow_ignores_events` |
| `test_tracker_link_requests.py::test_each_failure_from_its_cause_writes_nothing` | `test_tracker_links.py::test_each_refusal_returns_to_the_field`, `test_a_failed_unlink_is_shown` |
| `test_tracker_link_requests.py::test_replace_drops_the_old_entry_and_mark_and_a_late_mark_is_not_read` | `test_tracker_links.py::test_another_id_asks_before_replacing` |
| `test_tracker_link_requests.py::test_cancel_before_the_job_starts_writes_nothing`, `test_cancel_after_it_started_is_refused_and_the_result_comes` | `test_tracker_links.py::test_close_while_the_request_waits_cancels_it`, `test_close_after_the_job_started_waits_for_the_result`, `tests/qml/test_tracker_link_steps.py::test_the_close_button_while_the_job_runs` |
| `test_tracker_link_requests.py::test_no_secret_or_typed_text_anywhere` | `test_tracker_links.py::test_typed_text_is_never_logged`, `test_each_refusal_returns_to_the_field` |
| The other `test_tracker_link_requests.py` tests and `test_tracker_detail.py` | The service and the views, unchanged; covered by those tests |
| D4, D5: connect first | `test_tracker_links.py::test_not_connected_and_not_linked_connects_first`, `test_continue_after_connecting_goes_to_picking`, `test_linked_without_a_connection_connects_then_returns`, `test_a_plain_connect_still_closes_with_done` |
| The search seam: matches from the service and links by id | `seams/test_tracker_matches.py`, `test_tracker_search_requests.py`, `test_tracker_links.py::test_a_pick_sends_the_ref_to_the_link_job`, `test_unlink_after_a_pick_goes_through_the_service`, `test_a_match_without_a_ref_cannot_be_picked`, `test_a_failed_search_shows_its_reason`, `test_a_reason_is_not_shown_beside_matches_and_is_cleared_by_a_new_search`, `test_a_late_answer_after_enter_instead_is_ignored`, `test_the_default_search_is_the_service_one`, `test_a_match_with_a_ref_is_a_real_link`, `test_closing_forgets_the_search_and_the_text`, `test_no_match_found`, `test_launch_backend.py::test_the_tracker_search_is_the_service_one`, `test_add_by_name.py::test_the_seams_name_their_samples`, `tests/qml/test_tracker_link_steps.py::test_a_click_on_an_entry_links_it`, `test_an_empty_search_shows_its_reason`, `test_five_entries_fit_the_window` |
| D10, D11: Sync now and "Last synced" | `test_tracker_links.py::test_sync_now_hands_over_to_the_sync`, `test_the_card_says_when_it_was_synced`, `test_the_card_without_a_record_and_damaged` |
| The card and the steps (sections 6, 8) | `tests/qml/test_detail_trackers_card.py`, `tests/qml/test_tracker_link_steps.py` |
| Rows follow the events and the reload | `test_tracker_links.py::test_rows_follow_the_events_and_the_reload`, `test_open_chooses_the_step_by_the_pair`, `test_trackers_vm.py::test_it_refreshes_on_reload` |

## S37

The import from the trackers, as a view-model with nothing drawn yet:
which lists are read, connecting first, reading, the plan with its
filter, sort and ticks, the row editor, matching the new series to a
source, the confirm step, the import and its result. The rows come
from the engine's session; the matching uses the `add_by_name` sample
seam, which finds only well-known titles and makes their address from
the title. The QML dialog follows in S38, so the widget's keyboard and
window cases are mapped to the behaviour they check.

| Widget test or row | Qt Quick tests |
|---|---|
| `components/test_tracker_import_dialog.py::test_from_the_tab_by_keyboard_to_a_review_and_out` | `test_tracker_import.py::test_open_reads_both_lists_when_both_are_connected`, `test_open_picks_the_connected_list`, `test_reading_lines_then_the_plan`, `test_closing_elsewhere_closes`, `test_after_a_close_the_request_ends_and_the_counts_are_asked_again` |
| `components/test_tracker_import_dialog.py::test_2000_rows_in_the_window` | `test_import_rows_model.py` (a refresh draws shown rows only; an edit never moves a row), `test_import_filter.py` |
| `components/test_tracker_import_dialog.py::test_the_table_toggles_once_and_filters_only_on_apply` | `test_tracker_import.py::test_a_tick_redraws_its_row`, `test_bulk_ticks_of_the_shown_rows_and_unselect_all`, `test_the_sort_and_its_words`, `test_import_filter.py` |
| `components/test_tracker_import_dialog.py::test_edit_row_renames_links_and_follows` | `test_tracker_import_edit.py::test_a_title_edit_and_a_refused_one`, `test_link_choices_as_the_widget_builds_them`, `test_set_link_takes_only_an_offered_value`, `test_follow_choices_and_set_follow`, `test_removing_the_source_switches_auto_download_off_and_says_so` |
| `components/test_tracker_import_dialog.py::test_a_whole_import_writes_what_was_chosen_and_nothing_else` | `test_tracker_import.py::test_with_auto_download_the_confirm_step_comes_first`, `test_without_auto_download_the_primary_imports_at_once`, `test_the_result_and_its_toast`; the engine's own import tests, unchanged |
| `components/test_tracker_import_dialog.py::test_every_ending_leaves_the_files_and_the_service_as_they_should_be` | `test_tracker_import.py::test_an_import_that_does_not_start`, `test_a_refusal_an_edit_can_cure_goes_back_to_its_row`, `test_a_refusal_only_a_new_read_can_follow`, `test_a_failed_import`, `test_each_failed_read`, `test_closing_waits_while_the_import_runs` |
| D4: another list or a new read after edits | `test_tracker_import.py::test_another_list_without_edits_is_read_at_once`, `test_another_list_after_edits_asks_first`, `test_read_again_after_edits_asks_first`, `test_tracker_import_edit.py::test_matching_is_not_a_user_edit` |
| D10: a row still needing a choice | `test_tracker_import.py::test_a_row_still_needing_a_choice_opens_in_the_editor`, `test_a_refusal_about_another_row_makes_it_current` |
| The sample seam: matching new series | `test_tracker_import_edit.py::test_a_known_title_gets_the_seam_source`, `test_an_unknown_title_reads_no_source_found`, `test_rows_waiting_for_their_lookup_read_finding`, `test_a_user_source_is_never_overwritten`, `test_a_removed_source_is_not_matched_again`, `test_a_new_plan_cancels_the_pending_lookup_and_its_late_answer_is_ignored`, `test_a_close_cancels_the_pending_lookup`, `test_a_refused_address_counts_as_none` |
| The finder answers its owner only | `test_tracker_import_edit.py::test_a_pasted_source_and_the_finder`, `test_the_finder_chosen_for_the_edit_dialog_changes_no_import_row`, `test_edit_series_vm.py::test_the_finder_chosen_for_an_import_row_changes_no_edit_dialog` |
| No row key or id in a sentence; the lifetime | `test_tracker_import.py::test_no_row_key_or_id_in_a_sentence`, `test_close_leaves_the_bus_and_a_deleted_view_model_ignores_events` |

## S38

The "Import a list" dialog over the S37 view-model, opened from
Settings → Trackers → Import and from the empty shelf's third card:
the account switch, each step's body and footer, the list of series
with its filter, menus and keys, a row's editor, the confirm step and
the result. The source cell and the editor's "Finding…" run on the
`add_by_name` sample seam of S37.

| Widget test or row | Qt Quick tests |
|---|---|
| `components/test_tracker_import_dialog.py::test_from_the_tab_by_keyboard_to_a_review_and_out` | `tests/qml/test_import_dialog.py::test_the_tab_order_on_the_review`, `test_enter_on_arrival_never_imports`, `tests/qml/test_import_entry_points.py::test_the_settings_row_opens_the_import` |
| `components/test_tracker_import_dialog.py::test_2000_rows_in_the_window` | `tests/qml/test_import_dialog.py::test_a_long_list_scrolls_and_follows_the_asked_row`, `test_the_dialog_is_720_wide_and_narrower_in_a_small_window` |
| `components/test_tracker_import_dialog.py::test_the_table_toggles_once_and_filters_only_on_apply` | `tests/qml/test_import_dialog.py::test_a_click_and_space_tick_and_return_and_the_pencil_open`, `test_the_filter_applies_after_the_pause`, `test_each_choice_menu` |
| `components/test_tracker_import_dialog.py::test_edit_row_renames_links_and_follows` | `tests/qml/test_import_editor.py::test_import_title_and_the_finder`, `test_link_and_follow_choices`, `test_the_address_then_auto_download_then_removing_the_source` |
| D3-D8: steps, footer and lines | `tests/qml/test_import_dialog.py::test_each_step_and_its_footer`, `test_the_steps_that_only_say_something`, `test_without_anything_to_import_the_primary_is_absent`, `test_tracker_import.py::test_the_footer_note`, `test_with_nothing_to_do_the_footer_says_so`, `test_back_from_the_confirm_step` |
| Rows: geometry, dimmed rows, the account switch | `tests/qml/test_import_dialog.py::test_row_geometry`, `test_a_row_without_a_box_is_dimmed_and_opens`, `test_the_account_switch` |
| The editor shows only what applies | `tests/qml/test_import_editor.py::test_a_new_row_shows_its_controls`, `test_a_linked_row_shows_no_control` |
| Closing while the import runs | `tests/qml/test_import_dialog.py::test_the_close_button_while_importing_asks_and_the_dialog_stays` |
| D9, D10: the entry points | `tests/qml/test_import_entry_points.py::test_the_settings_row_opens_the_import`, `test_without_a_connected_account_it_opens_on_connect`, `test_the_empty_shelf_card_opens_the_import`, `tests/qml/test_settings_trackers.py::test_the_tab_loads_with_its_sections`, `tests/qml/test_library_home.py::test_first_launch_cards` |

## S43

The first run once the window is up: the state recovery and settings
validation notices (the confirm dialog with one button), "Where should
downloads go?" for a new library, and the browser components question
with the installer of S32. Nothing runs on sample data.

| Widget test or row | Qt Quick tests |
|---|---|
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_installed_browsers_ask_nothing` | `test_first_run_vm.py::test_found_components_ask_nothing_and_forget_a_skip`, `test_an_unknown_answer_asks_nothing` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_skip_opens_the_app_and_is_remembered` | `test_first_run_vm.py::test_skip_is_remembered_and_said`, `test_closing_the_question_is_a_skip`, `tests/qml/test_browser_ask_dialog.py::test_escape_skips` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_after_a_skip_the_next_launch_does_not_ask` | `test_first_run_vm.py::test_skip_is_remembered_and_said` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_quit_exits` | `test_first_run_vm.py::test_quit_closes_the_window_once`, `tests/qml/test_browser_ask_dialog.py::test_quit_closes_the_window` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_install_success` | `test_first_run_vm.py::test_an_install_that_succeeds` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_failed_install_asks_again_with_the_reason_and_can_skip` | `test_first_run_vm.py::test_a_failed_install_can_be_skipped`, `tests/qml/test_browser_ask_dialog.py::test_a_failed_install_comes_back_with_its_details` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_failed_install_can_be_retried` | `test_first_run_vm.py::test_a_failed_install_asks_again_with_the_reason_and_can_be_retried` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_cancelled_install_is_not_reported_as_a_failure` | `test_first_run_vm.py::test_a_cancelled_install_asks_again_without_a_failure`, `test_browser_install_vm.py::test_outcome_after_a_cancel` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_browsers_found_later_clear_the_skip` | `test_browser_install_vm.py::test_a_probe_that_finds_the_components_forgets_the_skip` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_works_without_a_config` | `test_first_run_vm.py::test_without_services_nothing_is_asked`, `test_first_run_core.py::test_the_plan_without_config_or_state` |
| `test_first_run.py::TestSettingsBrowserSection::test_install_from_settings_clears_the_skip` | `test_browser_install_vm.py::test_success_marks_installed_clears_the_skip_flag_and_toasts` (unchanged) |
| `test_first_run.py::TestDownloadLocation::test_asked_for_a_new_library_once`, `test_library_with_manga_is_left_alone` | `test_download_location.py::test_asked_for_a_new_library_once`, `test_a_library_with_manga_is_left_alone`, `test_first_run_core.py::test_the_plan_holds_what_applies_in_order` |
| `test_first_run.py::TestDownloadLocation::test_folder_check` | `test_download_location.py::test_the_folder_check`, `test_an_unwritable_folder_is_refused`, `test_a_check_that_raises_says_why_and_restores_the_setting` |
| `test_first_run.py::TestDownloadLocation::test_dialog_shows_the_default_and_saves_the_choice` | `test_first_run_vm.py::test_a_good_folder_is_saved_and_shown_everywhere`, `tests/qml/test_download_location_dialog.py::test_the_layout_and_the_field`, `test_use_this_folder_saves_it` |
| `test_first_run.py::TestDownloadLocation::test_unusable_folder_keeps_the_dialog_open` | `test_first_run_vm.py::test_an_unusable_folder_keeps_the_dialog_with_the_reason`, `tests/qml/test_download_location_dialog.py::test_enter_with_an_unusable_folder_says_why_and_stays` |
| `test_first_run.py::TestDownloadLocation::test_closing_keeps_the_folder_and_is_not_asked_again` | `test_first_run_vm.py::test_closing_keeps_the_folder_and_is_not_asked_again`, `tests/qml/test_download_location_dialog.py::test_every_way_out_keeps_the_folder_and_is_recorded` |
| `test_first_run.py::TestDownloadLocation::test_first_run_setup_skips_the_dialog_when_not_needed`, `test_first_run_setup_refreshes_what_shows_the_folder` | `test_first_run_vm.py::test_closing_keeps_the_folder_and_is_not_asked_again` (second start), `test_a_good_folder_is_saved_and_shown_everywhere` (the reload) |
| Browse | `test_first_run_vm.py::test_browse_fills_the_field_and_clears_the_problem`, `tests/qml/test_download_location_dialog.py::test_browse_fills_the_field` |
| The two notices (`launch_gui`) | `test_first_run_vm.py::test_the_notices_come_one_after_the_other`, `test_dialogs.py::test_a_notice_has_one_button_and_closes_either_way`, `tests/qml/test_dialog_host.py::test_a_notice_has_one_focused_button` |
| D3: one at a time | `test_first_run_vm.py::test_a_dialog_of_the_user_holds_the_next_step` |
| D2: the probe answers late or early | `test_first_run_vm.py::test_a_probe_that_answers_late_still_asks`, `test_a_probe_that_answers_during_the_folder_question_waits_for_it` |
| Offline install | `test_first_run_vm.py::test_offline_the_question_comes_back` |
| Saves that fail; close; the lifetime | `test_first_run_vm.py::test_a_save_that_raises_does_not_stop_the_sequence`, `test_close_stops_the_sequence`, `test_a_question_closed_after_close_records_nothing`, `test_the_view_model_goes_with_its_last_reference` |
| How an install ended | `test_browser_install_vm.py::test_outcome_failure_and_dialog_closed`, `test_outcome_after_a_cancel` |
| `test_first_run.py::TestAboutShowsTheDownloadFolder` | mapped in the S36 section (the About tab) |

## S44

Closing the window: the downloads question, the two save questions, the
reading position, the closing wait and the last save's message, as the
widget window's `closeEvent` and `_close_window`. The confirm dialog
asks; nothing runs on sample data.

| Widget test or row | Qt Quick tests |
|---|---|
| `test_app_close_downloads.py::TestCloseQuestion::test_idle_close_asks_nothing_and_shows_no_wait` | `test_close_flow.py::test_nothing_running_closes_on_the_first_request`, `test_no_wait_is_shown_when_the_work_has_ended` |
| `test_app_close_downloads.py::TestCloseQuestion::test_keep_downloading_changes_nothing_and_asks_again` | `test_close_flow.py::test_keep_downloading_leaves_everything_as_it_was`, `test_download_work_is_asked_about_with_its_counts` |
| `test_app_close_downloads.py::TestCloseQuestion::test_held_chapters_only_are_asked_about_and_stop_at_once` | `test_close_flow.py::test_download_work_is_asked_about_with_its_counts`, `test_the_texts_name_both_waiting_and_held` |
| `test_app_close_downloads.py::TestCloseQuestion::test_a_pending_download_request_is_asked_about_and_queues_nothing` | `test_close_flow.py::test_download_work_is_asked_about_with_its_counts` (listing), `test_download_work_keeps_a_listing_added_while_handling` |
| `test_app_close_downloads.py::TestCloseQuestion::test_a_finished_request_still_in_the_bus_is_handled_first` | `test_close_flow.py::test_download_work_counts_after_the_published_events` |
| `test_app_close_downloads.py::TestCloseDrain::test_stop_drops_the_queue_and_records_running_ones_first` | `test_close_flow.py::test_nothing_running_closes_on_the_first_request` (the order), `test_owned_settled_needs_no_job_and_an_empty_queue` |
| `test_app_close_downloads.py::TestCloseDrain::test_a_counted_job_in_flight_is_waited_for` | `test_close_flow.py::test_the_wait_follows_the_work_and_ends_with_it` |
| `test_app_close_downloads.py::TestCloseDrain::test_a_loop_ended_from_outside_still_waits` | Replaced by design: the flow runs no nested loop (D2); a quit without the window asks nothing and `shutdown` still waits (`test_controller.py::test_shutdown_waits_for_owned_work`) |
| `test_app_close_downloads.py::TestCloseDrain::test_the_wait_cannot_be_dismissed_and_ends_by_itself` | `tests/qml/test_close_flow.py::test_the_wait_has_no_button_shows_its_text_and_stays_on_escape`, `test_close_flow.py::test_a_wait_closed_from_elsewhere_still_ends` |
| `test_app_close_downloads.py::TestCloseFences::test_a_request_result_while_closing_changes_nothing`, `test_no_toast_summary_or_hold_notice_while_closing`, `test_a_failure_while_closing_keeps_its_notification` | Unchanged fences of the controller (`controller.closing`): `test_admission.py::test_nothing_is_queued_while_closing`, `test_batches.py::test_nothing_is_said_while_closing`, `test_controller_events.py::test_source_hold_is_silent_while_closing` |
| `test_app_close_downloads.py::TestCloseFences::test_a_second_close_while_one_runs_is_refused` | `test_close_flow.py::test_a_request_while_the_flow_runs_changes_nothing` |
| `test_app_close_downloads.py::TestCloseFailureGates::test_refused_settings_save_keeps_the_downloads` | `test_close_flow.py::test_settings_that_cannot_be_saved_keep_it_open_and_a_new_close_retries` |
| `test_app_close_downloads.py::TestCloseFailureGates::test_refused_state_save_keeps_the_downloads` | `test_close_flow.py::test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it` |
| `test_app_close_downloads.py::TestCloseFailureGates::test_close_without_saving_still_stops_waits_and_reports` | `test_close_flow.py::test_close_without_saving_the_settings_goes_on_without_asking_again`, `test_close_wiring.py::test_the_teardown_hands_the_answer_to_the_reader`, `test_no_chapter_goes_to_the_trash_after_close_without_saving`, `test_a_failed_last_save_is_told_with_the_chosen_text` |
| `test_app_close_downloads.py::TestCloseFailureGates::test_a_failed_final_save_names_chapters_saved_while_closing` | `test_close_flow.py::test_the_last_save_texts`, `test_a_failed_last_save_is_recorded` |
| The reading position (issue #106) | `test_close_flow.py::test_the_reading_position_is_saved_between_the_two_saves_once`, `test_close_wiring.py::test_the_reader_saves_the_open_chapters_place_only` |
| The window's close | `tests/qml/test_close_flow.py::test_the_window_closes_only_when_the_flow_allows`, `test_close_wiring.py::test_the_services_build_the_flow_over_the_window_and_the_reader` |

## S45

MeManga's own title bar (custom chrome) with the system frame as the
safe fallback: the default on Linux under X11, chosen with the setting
elsewhere. New in the Qt Quick interface: the widget window always used
the system frame, so no widget test maps here.

| Row | Qt Quick tests |
|---|---|
| The choice over the switch, the setting, a failure, the marker and the default | `test_chrome_select.py::test_decide_over_every_row`, `test_shipped_defaults_are_custom_only_on_x11_and_the_backends_exist`, `test_the_key_is_read_by_presence`, `test_the_switch_shows_what_the_next_start_uses` |
| A backend that cannot be made or installed | `test_chrome_select.py::test_a_backend_that_cannot_be_made_gives_the_native_chrome`, `test_an_install_that_raises_is_reported`, `test_a_fallback_made_at_start_is_told_once` |
| The start marker | `test_chrome_select.py::test_make_returns_the_backend_and_sets_the_marker`, `test_the_marker_is_set_cleared_and_read`, `test_a_marker_found_at_start_gives_native_mode_and_records_start`, `test_the_first_frame_clears_the_marker` |
| A refused move or resize | `test_chrome_select.py::test_a_refused_move_or_resize_is_recorded_and_told_once`, `test_an_accepted_move_and_resize_report_nothing` |
| The Linux backend | `test_chrome_linux.py::test_linux_chrome_is_frameless_with_buttons_and_insets_while_windowed`, `test_fullscreen_has_no_buttons_and_no_insets`, `test_make_loads_the_linux_backend_by_its_path` |
| The native tier's new values | `test_chrome_native.py::test_native_mode_draws_no_buttons_and_no_insets`, `test_slots_do_nothing_without_a_window` |
| "Use the system title bar" | `test_settings_general.py::test_the_system_title_bar_field_is_off_unless_set`, `test_settings_general_vm.py::test_the_title_bar_switch_shows_the_systems_default`, `test_moving_the_title_bar_switch_writes_the_choice`, `test_turning_the_title_bar_switch_off_forgets_a_recorded_failure`, `test_a_failure_recorded_while_the_page_is_open_is_kept`, `test_a_reset_removes_the_title_bar_key`, `test_the_title_bar_row_is_there_only_where_a_title_bar_of_its_own_exists`, `tests/qml/test_settings_general.py::test_the_tab_follows_the_prototype`, `test_tab_order_of_the_general_tab` |
| The window buttons | `tests/qml/test_window_buttons.py::test_custom_mode_puts_three_buttons_at_the_right_edge`, `test_each_button_calls_its_action_and_maximise_shows_restore`, `test_tab_never_reaches_the_window_buttons` |
| The bars, the borders and the native mode | `tests/qml/test_title_bar_chrome.py::test_native_mode_draws_no_window_parts`, `test_a_drag_on_the_empty_bar_moves_the_window`, `test_a_double_click_on_the_empty_bar_maximises`, `test_each_resize_border_asks_for_its_edges`, `test_the_reader_bar_ends_with_the_buttons` |

## S46

MeManga's own title bar on Windows over the system frame (the frame's
styles stay; the title bar goes), opt-in. New in the Qt Quick interface:
the widget window always used the system title bar, so no widget test
maps here. Nothing in this slice is proven on Windows itself.

| Row | Qt Quick tests |
|---|---|
| The hit-test maths | `test_hit_test.py::test_signed_word`, `test_point_from_lparam_on_a_screen_left_of_and_above_the_primary`, `test_each_edge_and_corner`, `test_the_top_border_wins_over_the_caption_then_the_bar_is_caption`, `test_the_bar_s_regions`, `test_client_rect_is_inset_only_when_maximised`, `test_scale_rounds_to_whole_pixels` |
| The module on any system, its structures | `test_chrome_windows.py::test_the_module_imports_and_its_structures_have_the_windows_layout`, `test_the_real_user32_functions_and_structures` (Windows runner) |
| Install and its failure | `test_chrome_windows.py::test_install_installs_the_filter_and_asks_for_the_frame_again`, `test_an_install_that_raises_leaves_the_system_title_bar`, `test_without_user32_the_install_fails_and_the_title_bar_stays` |
| The messages | `test_chrome_windows.py::test_only_this_window_s_messages_are_answered`, `test_the_hit_test_follows_the_bar_and_the_scale`, `test_maximised_the_client_area_is_inset_by_the_frame`, `test_bar_values_from_qml_are_checked` |
| The maximise button | `test_chrome_windows.py::test_the_maximise_button_hovers_presses_and_toggles_once`, `tests/qml/test_title_bar_regions.py::test_the_maximise_button_shows_the_system_s_hover_and_press` |
| A filter that keeps failing, the end of the run | `test_chrome_windows.py::test_three_errors_give_the_title_bar_back_and_report_filter`, `test_release_stops_answering` |
| Opt-in | `test_chrome_windows.py::test_windows_stays_native_until_the_setting_is_turned_off`, `test_chrome_select.py::test_shipped_defaults_are_custom_only_on_x11_and_the_backends_exist`, `test_settings_general_vm.py::test_the_title_bar_row_is_there_only_where_a_title_bar_of_its_own_exists` |
| The bars' regions | `tests/qml/test_title_bar_regions.py::test_the_title_bar_reports_its_controls_and_again_after_a_resize`, `test_the_reader_bar_reports_its_controls`, `test_under_the_system_caption_the_drag_area_takes_nothing` |

## S47

MeManga's own title bar on macOS under the system's real traffic
lights, opt-in. New in the Qt Quick interface: the widget window always
used the system title bar, so no widget test maps here. Nothing in this
slice is proven on macOS itself.

| Row | Qt Quick tests |
|---|---|
| The Objective-C bridge | `test_objc_bridge.py::test_load_raises_os_error_without_the_library`, `test_load_types_the_runtime_functions`, `test_send_casts_to_the_call_s_prototype_and_passes_the_arguments`, `test_a_null_receiver_or_a_wrong_count_raises_before_any_call`, `test_selectors_are_registered_once_and_classes_must_exist`, `test_responds_asks_respondsToSelector_with_a_boolean_result`, `test_the_module_imports_without_the_library`, `test_the_real_runtime_answers_nsobject_class` (macOS runners) |
| Install, the toolbar and their failures | `test_chrome_macos.py::test_install_sets_the_three_values_in_order_and_attaches_the_toolbar`, `test_without_the_toolbar_calls_the_three_values_still_apply`, `test_before_macos_11_the_toolbar_has_no_style`, `test_a_null_window_changes_nothing_and_is_recorded`, `test_a_missing_runtime_is_an_install_failure`, `test_a_failure_after_the_mask_restores_the_saved_values` |
| The insets | `test_chrome_macos.py::test_insets_windowed_and_in_fullscreen` |
| After a state change | `test_chrome_macos.py::test_a_lost_setting_is_applied_again_after_a_state_change`, `test_three_failed_reapplies_stop_and_report` |
| Opt-in | `test_chrome_macos.py::test_macos_stays_native_until_the_setting_is_turned_off`, `test_chrome_select.py::test_shipped_defaults_are_custom_only_on_x11_and_the_backends_exist`, `test_settings_general_vm.py::test_the_title_bar_row_is_there_only_where_a_title_bar_of_its_own_exists` |
| The bars under the lights | `tests/qml/test_title_bar_macos.py::test_the_app_bar_clears_the_lights`, `test_the_reader_bar_clears_the_lights`, `test_a_drag_beside_the_lights_moves_and_a_double_click_zooms`, `test_with_the_insets_at_zero_the_bars_are_as_with_the_system_frame` |

## S61

The widget tests no slice named yet, and every test under
`tests/integration/`. "Kept" means the test checks code both interfaces
used and stayed when the widget interface went; "retired" means it
checked only the widget interface. Every interface feature and its tests are
listed in `parity_rows.py`, checked by `test_parity_rows.py`.

| Widget test | Qt Quick counterpart |
|---|---|
| `test_events.py` | kept: the event bus (`memanga/gui/events.py`) |
| `test_subprocess.py` | kept: `memanga/gui/_subprocess.py` |
| `test_trash.py` | kept: the system trash, used by the reader's removal |
| `test_tracker_service.py` | kept: the tracker service; `test_the_app_shows_what_needs_the_user_and_arms_the_retry_timer` uses the widget window, its counterpart is `test_controller_trackers.py::test_finished_job_arms_the_retry_timer`, `test_finished_job_without_due_stops_the_timer` |
| `test_tracker_import_requests.py` | kept: the service's import requests; it borrows `SHOWS`, `STATUSES` and `big_library` from the widget import model, which go with the test when the widget interface goes |
| `components/test_flow.py` | retired: the widget flow layout (Qt Quick uses `Flow`) |
| `pages/test_page_modules.py` | retired: the widget page modules |
| `pages/test_settings_layout.py` | retired: the widget settings layout; `tests/qml/test_settings_frame.py::test_the_frame_follows_the_prototype` |
| `theme/test_qss_builder.py` | retired: the widget style sheet; `tests/qml/test_theme_tokens.py::test_scheme_values_light`, `test_scheme_values_dark` |
| `theme/test_subscriptions.py` | retired: the widget theme subscribers; QML binds to `Theme`, `test_appearance.py::test_set_theme_stores_and_signals_once` |
| `theme/test_tokens.py` | retired: the widget tokens; status labels and order are pinned by `test_strings.py::test_status_order_and_labels_match_the_current_interface` |

`test_launch_gui_state.py` checks `launch_gui`, which stayed. The tests
that named the window check what `launch_gui` hands to it; since S63 they
run on the Qt Quick start. The notices shown
after the window are the Qt Quick first-run sequence.

| Widget test | Qt Quick counterpart |
|---|---|
| `test_broken_config_shows_error_instead_of_crashing` | kept |
| `test_invalid_setting_is_shown_and_the_app_starts` | `test_first_run_core.py::test_the_plan_holds_what_applies_in_order`, `test_first_run_vm.py::test_the_notices_come_one_after_the_other` |
| `test_unloadable_state_shows_error_and_keeps_file` | kept |
| `test_damaged_state_warns_once_window_is_shown` | `test_first_run_core.py::test_the_plan_holds_what_applies_in_order`, `test_first_run_vm.py::test_the_notices_come_one_after_the_other` |
| `test_healthy_files_show_no_dialog` | `test_first_run_core.py::test_the_plan_holds_what_applies_in_order` |
| `test_desktop_file_name_is_set_before_the_application` | kept |
| `test_desktop_file_name_reaches_qt` | kept |
| `test_passed_objects_reach_the_window` | kept |
| `test_window_keeps_passed_config_and_state` | kept |
| `test_startup_problem_none_for_healthy_objects` | kept |
| `test_locked_config_dir_shows_error_and_loads_nothing` | kept |
| `test_window_holds_the_config_dir_lock` | kept |
| `test_direct_launch_uses_the_cli_default_folder` | kept |
| `test_direct_launch_uses_env_config_dir` | kept |
| `test_explicit_argument_wins_over_env` | kept |
| `test_cli_explicit_dir_reaches_the_window` | kept |
| `test_window_loads_and_locks_platform_folder` | kept |
| `test_runtime_log_and_lock_follow_the_window` | kept |
| `test_busy_platform_folder_shows_error_and_loads_nothing` | kept |
| `test_explicit_legacy_path_is_kept` | kept |
| `test_console_script_is_launch_gui` | kept |
| `test_direct_launch_redacts_url_credentials_in_logs` | kept |
| `test_launch_keeps_logging_set_up_by_the_caller` | kept |
| `test_repeated_direct_launch_adds_no_handlers` | kept |
| (the start of each interface) | `test_ui_switch.py::test_qt_quick_runs_none_of_the_widget_steps`, `test_qt_quick_that_cannot_start_hands_over_to_the_widgets`, `test_the_widget_interface_starts_as_before` |

| Widget test | Qt Quick counterpart |
|---|---|
| `components/test_tracker_dialogs.py::test_anilist_masked_field_browser_and_connect` | `test_tracker_connect.py::test_anilist_opens_its_page_and_takes_the_token`, `test_pasted_text_is_kept_nowhere`, `tests/qml/test_tracker_dialog.py::test_the_paste_step_hands_over_and_empties_the_field` |
| `components/test_tracker_dialogs.py::test_anilist_escape_before_and_during_the_identity_request` | `tests/qml/test_tracker_dialog.py::test_cancel_closes_and_cancels_the_request`, `test_tracker_connect.py::test_results_of_another_request_are_ignored` |
| `components/test_tracker_dialogs.py::test_myanimelist_listener_cancel_escape_paste_form_and_a_held_port` | `test_tracker_connect.py::test_myanimelist_waits_for_the_browser`, `test_myanimelist_can_take_the_address_instead`, `test_a_busy_port_falls_back_to_pasting` |
| `components/test_tracker_dialogs.py::test_an_account_switch_defaults_to_cancel` | `tests/qml/test_tracker_dialog.py::test_confirm_saving_and_connected` |
| `components/test_tracker_dialogs.py::test_disconnect_defaults_to_cancel_and_says_how_to_revoke` | `tests/qml/test_tracker_dialog.py::test_the_disconnect_step`, `test_tracker_connect.py::test_disconnect_without_links_has_no_checkbox` |
| `components/test_tracker_dialogs.py::test_a_keyboard_only_anilist_connect` | `tests/qml/test_tracker_dialog.py::test_enter_in_the_paste_field_hands_over_too`, `test_the_paste_step_hands_over_and_empties_the_field` |
| `components/test_tracker_import_model.py::test_2000_rows_answer_every_role_from_the_cached_views` | `test_import_rows_model.py::test_refresh_draws_shown_rows_only` |
| `components/test_tracker_import_model.py::test_defaults_no_source_and_no_auto_download_on_any_row` | `test_import_rows_model.py::test_a_new_series_row` |
| `components/test_tracker_import_model.py::test_check_boxes_by_state` | `test_import_rows_model.py::test_a_skipped_row_has_no_box_and_no_source`, `test_a_suggested_row_and_a_row_on_both_lists` |
| `components/test_tracker_import_model.py::test_a_row_is_its_key_under_sort_and_filter` | `test_import_rows_model.py::test_a_filter_or_a_sort_changes_the_rows` |
| `components/test_tracker_import_model.py::test_the_filter_is_frozen_until_it_is_set_again` | `test_import_filter.py::test_what_the_filter_hides` |
| `components/test_tracker_import_model.py::test_an_edit_never_moves_a_row_and_ties_keep_the_plan_order` | `test_import_rows_model.py::test_an_edit_redraws_its_row_and_never_moves_one`, `test_import_filter.py::test_titles_sort_both_ways_and_equal_rows_keep_the_plan_order` |
| `components/test_tracker_import_model.py::test_a_source_enables_auto_download_and_unselecting_turns_it_off` | `test_tracker_import_edit.py::test_removing_the_source_switches_auto_download_off_and_says_so`, `tests/qml/test_import_editor.py::test_the_address_then_auto_download_then_removing_the_source` |
| `components/test_tracker_import_model.py::test_every_cell_has_a_sentence_and_the_headers_have_text` | retired: the widget table's cells and headers; the rows' texts: `test_import_rows_model.py::test_every_row_shows_in_list_order` |
| `components/test_tracker_import_model.py::test_a_bulk_edit_is_one_model_reset` | `test_import_rows_model.py::test_refresh_draws_shown_rows_only` |
| `components/test_tracker_import_model.py::test_a_sort_stays_when_the_filter_is_narrowed_and_widened` | `test_import_rows_model.py::test_a_filter_or_a_sort_changes_the_rows` |
| `components/test_tracker_import_model.py::test_refresh_all_is_one_change_and_keeps_the_order` | `test_import_rows_model.py::test_refresh_draws_shown_rows_only` |
| `components/test_tracker_import_model.py::test_cached_sort_values_equal_fresh_ones` | `test_import_filter.py::test_sort_values_of_the_import_and_auto_columns` |
| `components/test_tracker_import_model.py::test_the_view_sets_its_columns_once_the_header_has_them` | retired: the widget table header |

Every test under `tests/integration/`. The reader tests below are under
`reader/` unless named otherwise.

| Integration test | Qt Quick counterpart |
|---|---|
| `test_issue_regressions.py::test_issue_13_palette_matches_token` | `tests/qml/test_theme_tokens.py::test_scheme_values_dark`, `test_palette_follows_the_theme` |
| `test_issue_regressions.py::test_issue_14_cancel_all_drains_queue` | `test_downloads_vm.py::test_cancel_all_drops_queued_flags` |
| `test_issue_regressions.py::test_issue_15_preserves_downloaded_list` | `test_library_vm.py::test_menu_requests`, `test_admission.py::test_explicit_download_skips_already_downloaded` |
| `test_issue_regressions.py::test_library_download_all_carries_its_range` | `test_library_vm.py::test_menu_requests`, `tests/qml/test_library_tools.py::test_menu_requests` |
| `test_issue_regressions.py::test_issue_16_ctrl_wheel_zooms` | `test_reader_vm.py::test_ctrl_wheel_zooms_at_the_pointer`, `tests/qml/test_reader_zoom.py::test_ctrl_wheel_zooms_at_the_pointer` |
| `test_issue_regressions.py::test_issue_16_plain_wheel_does_not_zoom` | `tests/qml/test_reader_zoom.py::test_a_plain_wheel_scrolls_the_strip_at_once`, `test_reader_vm.py::test_a_plain_wheel_scrolls_as_the_users_move` |
| `test_issue_regressions.py::test_issue_18_chapter_read_state_persists` | kept: the state only |
| `test_issue_regressions.py::test_issue_18_library_card_shows_read_count` | `test_library_model.py::test_build_row_fills_every_role` |
| `test_issue_regressions.py::test_issue_20_from_chapter_threshold` | `test_download_range.py::test_accept`, `test_selection` |
| `test_issue_regressions.py::test_issue_21_drag_pans_when_zoomed` | `test_reader_vm.py::test_a_drag_pans_from_where_it_began`, `tests/qml/test_reader_zoom.py::test_a_left_drag_pans_past_the_threshold` |
| `test_issue_regressions.py::test_issue_23_all_formats_under_manga_subfolder` | kept: the downloader only |
| `test_issue_regressions.py::test_issue_40_pause_resume_keeps_queue` | kept for the worker (`tests/unit/gui/test_workers.py::test_pause_resume_drains_everything`, `test_resume_refills_all_free_slots`); `test_downloads_vm.py::test_pause_all_toggles_worker_flag` |
| `test_issue_regressions.py::test_issue_43_down_up_arrows_scroll` | `test_reader_vm.py::test_reading_keys_scroll_the_strip_as_the_users_move` |
| `test_issue_regressions.py::test_issue_43_left_right_arrows_keep_the_chapter` | `test_turning.py::test_page_keys_move_most_of_a_screen_and_arrows_stay`, `test_reader_chapters_vm.py::test_n_and_p_open_the_neighbours` |
| `test_issue_regressions.py::test_issue_43_right_arrow_pans_when_zoomed` | `test_turning.py::test_page_keys_move_most_of_a_screen_and_arrows_stay` |
| `test_issue_regressions.py::test_issue_45_reader_does_not_mark_middle_as_read` | `test_reader_chapters_vm.py::test_the_readers_own_move_to_the_end_never_marks`, `test_a_restored_place_is_not_marked_on_opening` |
| `test_issue_regressions.py::test_issue_45_reader_marks_read_at_end` | `test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once` |
| `test_issue_regressions.py::test_issue_104_removes_chapter_after_read` | `test_removal.py::test_leaving_removes_at_the_first_idle_tick` |
| `test_issue_regressions.py::test_issue_104_next_survives_current_download_cleanup` | `test_session.py::test_the_next_chapter_queues_the_finished_one`, `test_removal.py::test_a_chapter_opened_again_keeps_its_file` |
| `test_issue_regressions.py::test_issue_104_107_prefetch_keeps_immediate_next_after_cleanup` | `test_prefetch.py::test_stale_cache_forces_lookup_then_prefetches_successor`, `test_prefetch_resolves_labelled_successor` |
| `test_issue_regressions.py::test_issue_104_disabled_keeps_chapter` | `test_removal.py::test_the_setting_turned_off_removes_nothing` |
| `test_issue_regressions.py::test_issue_293_malformed_flag_keeps_chapter` | `test_removal.py::test_only_a_real_true_removes` |
| `test_issue_regressions.py::test_issue_104_deletion_failure_keeps_downloaded` | `test_removal.py::test_a_refusing_trash_keeps_the_file_and_the_record` |
| `test_issue_regressions.py::test_issue_32_single_mode_arrows_turn_pages` | `test_reader_vm.py::test_reading_keys_turn_left_to_right_and_page_up_lands_at_the_bottom` |
| `test_issue_regressions.py::test_issue_32_single_mode_space_pgdn_home_end` | `test_turning.py::test_space_scrolls_the_page_then_turns`, `test_first_and_last_view`, `test_home_and_end_leave_a_panel_and_never_show_one` |
| `test_issue_regressions.py::test_issue_32_double_mode_steps_by_spread` | `test_paged.py::test_views`, `tests/qml/test_reader_paged.py::test_a_wide_page_is_alone_in_double` |
| `test_issue_regressions.py::test_issue_32_right_at_last_page_stays_in_chapter` | `test_turning.py::test_end_panel_then_a_calm_second_press_crosses`, `test_held_keys_stop_at_the_first_and_last_view` |
| `test_issue_regressions.py::test_issue_32_up_down_scroll_within_page_when_zoomed` | `test_turning.py::test_space_scrolls_the_page_then_turns` |
| `test_issue_regressions.py::test_issue_32_last_page_marks_chapter_read` | `test_reader_chapters_vm.py::test_paged_arrival_on_the_last_view_marks` |
| `test_issue_regressions.py::test_issue_32_mode_persists_per_manga` | `test_reader_vm.py::test_set_layout_switches_stores_and_announces_once`, `test_options.py::test_each_option_follows_series_global_then_built_in` |
| `test_issue_regressions.py::test_issue_32_legacy_dual_page_config_maps_to_double` | `test_options.py::test_the_layout_follows_series_global_then_the_old_boolean` |
| `test_issue_regressions.py::test_issue_32_detail_layout_dropdown_persists` | `test_detail_cards.py::test_set_layout`, `tests/qml/test_detail_cards.py::test_layout_segmented` |
| `test_issue_regressions.py::test_issue_49_next_chapter_label_legible` | retired: a widget style sheet cascade, which QML has not; the panel: `tests/qml/test_reader_chapters.py::test_the_end_panel_replaces_the_last_view` |
| `test_issue_regressions.py::test_issue_55_detail_renders_with_email_delivery` | `test_detail_cards.py::test_kindle_follows_the_scope_without_a_choice`, `tests/qml/test_detail_cards.py::test_kindle_toggle` |
| `test_issue_regressions.py::test_issue_55_email_enabled_is_bool` | kept: the config only |
| `test_issue_regressions.py::test_issue_111_sanitized_title_folder` | `test_artifact.py::test_a_title_that_needs_sanitising_uses_the_sanitised_folder` |
| `test_issue_regressions.py::test_issue_111_part_style_chapter_label` | `test_artifact.py::test_the_older_label_forms_are_found` |
| `test_issue_regressions.py::test_issue_241_reader_opens_padded_and_legacy_chapter_files` | `test_artifact.py::test_the_older_label_forms_are_found`, `test_the_current_label_wins_over_older_forms` |
| `test_issue_regressions.py::test_issue_241_reader_opens_long_title_chapter_files` | `test_artifact.py::test_a_long_title_uses_the_shortened_current_name` |
| `test_issue_regressions.py::test_issue_111_raw_locations_still_load` | `test_artifact.py::test_the_raw_title_folder_is_a_fallback` |
| `test_issue_regressions.py::test_invalid_legacy_title_folder_is_ignored` | `test_artifact.py::test_a_series_link_leaving_the_download_directory_is_ignored`, `test_containment` |
| `test_issue_regressions.py::test_invalid_chapter_image_folder_is_ignored` | `test_artifact.py::test_an_invalid_chapter_label_folder_is_ignored` |
| `test_download_flow.py::test_download_writes_under_manga_subfolder` | kept: the downloader only |
| `test_download_flow.py::test_check_then_download_loop` | `test_library_vm.py::test_menu_requests`, `test_admission.py::test_explicit_download_skips_already_downloaded` |
| `test_keyboard_shortcuts.py::test_cmd_k_shortcut_registered` | `tests/qml/test_search_page.py::test_ctrl_k_from_the_library_focuses_the_field` |
| `test_keyboard_shortcuts.py::test_focus_search_navigates_and_focuses` | `tests/qml/test_search_page.py::test_ctrl_k_from_the_library_focuses_the_field`, `tests/qml/test_navigation.py::test_shortcuts_change_pages` |
| `test_modal_flow.py::test_add_manga_modal_writes_config` | `test_add_manga_vm.py::test_add_writes_the_entry_and_closes`, `test_add_series.py::test_add_entry_appends_and_saves` |
| `test_modal_flow.py::test_download_from_modal_passes_value_to_callback` | `test_download_range.py::test_accept`, `tests/qml/test_download_range.py::test_the_check_box_skips_chapters_on_this_device` |
| `test_theme_switch.py::test_palette_flips_on_theme_switch` | `tests/qml/test_theme_tokens.py::test_palette_follows_the_theme` |
| `test_theme_switch.py::test_subscribers_called_in_order` | retired: the widget theme subscribers; `test_appearance.py::test_set_theme_stores_and_signals_once` |
| `test_theme_switch.py::test_persists_across_restarts` | `test_appearance.py::test_stored_theme_is_used`, `tests/qml/test_theme_tokens.py::test_theme_choice_is_stored` |
| `test_theme_switch.py::test_pages_render_in_both_themes` | retired: the widget pages; `tests/qml/test_search_page.py::test_dark_and_narrow_have_no_overlap`, `tests/qml/test_theme_tokens.py::test_palette_follows_the_theme` |

New in this slice: the Qt Quick tests for three assistive-technology
rows that had none (`tests/qml/test_toast_host.py::test_each_toast_is_announced_once`,
`tests/qml/test_downloads_page.py::test_a_row_and_its_button_are_named`,
`tests/qml/test_sources_grid.py::test_a_tile_is_named_by_its_domain`).

## S62

Qt Quick is the default interface (`test_ui_switch.py::test_qml_is_the_default`,
`test_widgets_are_chosen_by_the_variable`, `test_other_values_keep_qml`,
`test_the_fallback_logs_the_hand_over`). The start-up tests in
`test_launch_gui_state.py` run on the default path; the three that check
the widget warning box (`test_invalid_setting_is_shown_and_the_app_starts`,
`test_damaged_state_warns_once_window_is_shown`,
`test_passed_objects_reach_the_window`) choose the widget interface. Qt Quick
shows the same notices in its first run sequence (`test_first_run_core.py`,
`test_first_run_vm.py`).

## S63

The reader's page geometry and page files leave the widget package:
`memanga/gui/pages/reader_layout.py` is `memanga/gui/quick/reader/layout.py`
and `reader_pages.py` is `reader/page_files.py`. Their test moves with
them: `pages/test_reader_layout.py` is `reader/test_layout.py`, unchanged
but for the import.

The widget tests no earlier line names, one by one. A reader test the
earlier slices recorded only by its class is named here too.

| Widget test | Qt Quick counterpart |
|---|---|
| `components/test_components.py::TestBrandMark::test_constructs_with_default_size`, `test_small_variant`, `test_paints_the_app_artwork` | `tests/qml/test_shell_smoke.py::test_brand_is_the_serif_wordmark`, `tests/qml/test_title_bar.py::test_wordmark_unchanged` (the brand is the serif wordmark; the artwork is the window icon, `tests/unit/gui/test_app_icon.py`) |
| `components/test_components.py::TestBrandMark::test_repaints_on_theme_change` | `tests/qml/test_primitives.py::test_label_tones_follow_the_theme` |
| `components/test_components.py::TestSidebar::test_has_all_nav_buttons` | `tests/qml/test_title_bar.py::test_five_tabs_in_order_with_their_labels` |
| `components/test_components.py::TestSidebar::test_set_active_marks_button` | `tests/qml/test_title_bar.py::test_library_tab_is_selected_at_start`, `test_bell_opens_notifications_and_shows_selected` |
| `components/test_components.py::TestSidebar::test_detail_highlights_library` | `test_nav.py::test_open_detail_keeps_the_library_tab`, `tests/qml/test_navigation.py::test_detail_keeps_the_library_tab_selected` |
| `components/test_components.py::TestSidebar::test_selecting_the_same_highlight_again_restyles_nothing`, `test_changing_the_highlight_restyles_the_two_buttons`, `test_badge_style_follows_the_highlight_on_a_repeat`, `test_a_theme_switch_after_a_repeat_recolours_by_the_highlight` | retired: the widget sidebar's style sheet updates; the tabs bind their colours: `tests/qml/test_title_bar.py::test_tab_line_is_two_pixels_at_the_bottom_of_the_bar`, `tests/qml/test_shell_status.py::test_downloads_badge_and_its_name` |
| `components/test_components.py::TestMangaCard::test_update_cover_does_not_crash` | `test_covers.py::test_an_arrived_cover_is_ready_and_bumps_once`, `tests/qml/test_cover.py::test_a_cached_cover_is_shown_with_round_corners` |
| `components/test_components.py::TestContinueCard::test_click_invokes_callback` | `tests/qml/test_library_home.py::test_hero_opens_the_series`, `test_resume_opens_the_reader_placeholder` |
| `components/test_components.py::TestStatusDropdown::test_set_value_updates`, `test_emits_value_changed` | `test_detail_vm.py::test_set_status`, `test_set_status_ignores_unknown_and_equal`, `tests/qml/test_detail_page.py::test_status_pills` |
| `components/test_components.py::TestModeDropdown::test_set_value`, `test_unknown_value_rejected` | `test_detail_cards.py::test_set_mode`, `tests/qml/test_detail_cards.py::test_mode_segmented_follows_the_view_model` |
| `components/test_components.py::TestModalDialog::test_constructs_with_title`, `test_small_width` | `tests/qml/test_dialog_host.py::test_confirm_opens_with_its_texts`, `test_dialog_is_narrower_than_a_small_window` |
| `components/test_components.py::TestRemoveMangaModal::test_long_title_text_is_not_clipped_after_ticking` | `tests/qml/test_remove_dialog.py::test_a_long_title_wraps_in_the_heading`, `test_the_boxes_toggle_by_click_and_space_and_change_the_text` |
| `components/test_components.py::TestSearchResultRow::test_constructs_with_add_button`, `test_clicking_add_invokes_callback_with_result` | `tests/qml/test_search_page.py::test_rows_follow_the_prototype`, `test_search_vm.py::test_add_emits_the_result_once` |
| `components/test_components.py::TestSearchResultRow::test_set_chapter_count_shows_chip`, `test_zero_chapters_stays_hidden`, `test_failed_lookup_stays_hidden` | `test_search_vm.py::test_a_chapter_count_fills_the_meta_of_its_row` (0 and -1 leave the meta empty) |
| `components/test_components.py::TestIcons::test_known_icon_returns_qicon`, `test_unknown_icon_returns_empty`, `test_all_documented_icons_render` | retired: the widget icon set; the Qt Quick icons: `test_icon_render.py::test_icon_files_match_the_name_list`, `test_every_icon_draws_something`, `tests/qml/test_icons.py::test_icon_loads_and_names_its_image`, `test_empty_icon_name_requests_nothing` |
| `components/test_components.py::TestWrappingLabel::test_size_hints_follow_wrapped_text_height` | retired: the widget label's size hints; QML text wraps in its layout: `tests/qml/test_detail_cards.py::test_card_headings_wrap_instead_of_cutting` |
| `components/test_error_details.py::TestSummarizeError::test_short_text_unchanged`, `test_long_text_cut_at_a_word_with_ellipsis`, `test_single_line`, `test_redacts` | `test_errors.py::test_summary_is_one_redacted_line_within_the_limit`, `test_summary_cuts_at_a_word_and_marks_it` |
| `components/test_error_details.py::TestHelpers::test_has_more_detail` | `test_errors.py::test_has_more_detail` |
| `components/test_error_details.py::TestHelpers::test_tooltip_is_escaped_and_redacted`, `TestNotifyError::test_tooltip_is_bounded`, `TestProgressItemError::test_label_short_full_error_on_hover` | `test_chapter_rows.py::test_failed_tooltip_is_redacted_and_bounded`, `tests/qml/test_error_details_dialog.py::test_the_dialog_shows_notice_summary_text_and_hint` (the full text is in the details dialog) |
| `components/test_error_details.py::TestNotifyError::test_short_message_full_details`, `test_prefix_is_redacted_and_bounded` | `test_notifier.py::test_error_shortens_the_message_and_keeps_the_details`, `test_errors.py::test_notification_message_bounds_both_parts`, `test_controller_events.py::TestCheckError::test_title_in_the_message_is_redacted` |
| `components/test_error_details.py::TestNotifyError::test_secrets_never_stored` | `test_notifier.py::test_a_secret_or_an_address_in_an_error_is_never_stored` (new) |
| `components/test_progress_item.py::test_new_row_is_waiting`, `test_waiting_again_clears_pages_and_bar` | `test_downloads_vm.py::test_queued_again_shows_waiting_without_old_pages`, `test_rows_exist_before_the_page_was_opened` |
| `components/test_progress_item.py::test_running_says_so_before_the_first_page`, `test_status_tone_and_colour_follow_the_state` | `tests/qml/test_downloads_page.py::test_a_running_row_shows_progress`, `test_a_failed_row_is_red_and_dismissable` |
| `components/test_progress_item.py::test_held_and_stopped_have_no_bar` | `test_downloads_vm.py::test_held_and_stopped_rows_follow_the_worker` |
| `components/test_progress_item.py::test_saved_and_partial` | `test_downloads_vm.py::test_partial_and_saved_texts` |
| `components/test_progress_item.py::test_failed_row_says_when_the_old_copy_is_kept` | `test_downloads_vm.py::test_failed_redownload_row_says_the_copy_is_kept` |
| `components/test_progress_item.py::test_error_then_waiting_clears_the_error` | `test_downloads_vm.py::test_failed_row_queued_again_has_no_error` |
| `components/test_progress_item.py::test_x_button_has_room_for_its_glyph_under_the_app_theme`, `test_row_has_no_style_sheet_of_its_own`, `test_x_keeps_its_name_size_and_glyph_under_the_theme` | retired: the widget row's style sheet; the row and its button: `tests/qml/test_downloads_page.py::test_layout_follows_the_prototype`, `test_a_row_and_its_button_are_named` |
| `components/test_toast.py::TestToastColours::test_text_is_the_on_colour_of_the_fill`, `test_colours_follow_a_theme_switch`, `test_a_shown_toast_takes_the_new_colours`, `test_a_dismissed_toast_is_no_longer_subscribed` | retired: the widget toast's theme subscription (QML binds the toast to the theme); `tests/qml/test_theme_tokens.py::test_palette_follows_the_theme` |
| `components/test_toast.py::TestToastColours::test_unknown_kind_uses_the_accent` | `test_toasts.py::test_unknown_kind_is_info` |
| `components/test_toast.py::TestToastColours::test_message_is_plain_text_and_named` | `tests/qml/test_toast_host.py::test_toast_shows_text_bottom_centre`, `test_each_toast_is_announced_once` |
| `components/test_toast.py::TestToastStacking::test_toasts_do_not_overlap`, `test_dismissing_one_closes_the_gap` | `test_toasts.py::test_second_toast_waits_then_shows_on_expire` (one toast at a time) |
| `components/test_toast.py::TestToastStacking::test_toasts_follow_the_parent_width`, `test_long_message_wraps_inside_the_parent` | `tests/qml/test_toast_host.py::test_long_text_wraps_inside_the_window` |
| `components/test_toast.py::TestToastStacking::test_toasts_on_different_parents_are_independent` | retired: the window has one toast host (`tests/qml/test_toast_host.py::test_no_toast_initially`) |
| `pages/test_detail_chapter_list.py::TestHero::test_author_cannot_add_markup`, `test_title_is_plain_text` | `tests/qml/test_primitives.py::test_label_never_interprets_markup`, `test_remove_vm.py::test_a_title_with_markup_is_shown_as_typed` |
| `pages/test_detail_chapter_list.py::TestHero::test_cover_appears_when_its_download_finishes` | `test_covers.py::test_an_arrived_cover_is_ready_and_bumps_once`, `test_a_loaded_cover_on_the_bus_reaches_the_service` |
| `pages/test_library_improvements.py::TestFilterBarFits::test_filter_row_is_never_cut_off` | `tests/qml/test_library_tools.py::test_header_one_row_when_everything_fits`, `test_header_moves_tools_and_filter_together` |
| `pages/test_mangadex_attribution.py::TestCheckResultCache::test_group_credit_is_cached_and_survives_reload` | `reader/test_credit.py::test_the_saved_chapter_keeps_its_credit_after_a_refresh` |
| `pages/test_pages.py::test_page_navigates_without_crash` | `tests/qml/test_navigation.py::test_each_destination_shows_its_page` |
| `pages/test_pages.py::test_pages_handle_theme_switch` | `tests/qml/test_theme_tokens.py::test_palette_follows_the_theme`, `tests/qml/test_search_page.py::test_dark_and_narrow_have_no_overlap` |
| `pages/test_pages.py::test_download_complete_leaves_records_and_history_to_pipeline` | `test_batches.py::test_a_finished_download_leaves_the_records_and_the_history_to_the_pipeline` (new) |
| `pages/test_pages.py::test_download_complete_partial_adds_no_second_warning` | `test_batches.py::test_a_partial_download_adds_no_second_warning` (new) |
| `pages/test_pages.py::TestLibraryPage::test_empty_state_shows_hint` | `tests/qml/test_library_home.py::test_first_launch` |
| `pages/test_pages.py::TestLibraryPage::test_chip_filter_keys` | `tests/qml/test_library_shelf.py::test_chips_filter_the_grid`, `tests/qml/test_selection_controls.py::test_chip_click_and_keys` |
| `pages/test_pages.py::TestLibraryPage::test_library_refreshes_on_chapter_read_event` | `test_library_vm.py::test_each_event_schedules_one_refresh` (`chapter_read` among the events) |
| `pages/test_pages.py::TestDetailPage::test_download_all_requests_everything_and_keeps_state` | `test_library_vm.py::test_menu_requests`, `test_admission.py::test_explicit_download_skips_already_downloaded` (as `tests/integration/test_issue_regressions.py::test_issue_15_preserves_downloaded_list`) |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_shift_tab_back_to_next`, `test_tab_between_retry_buttons` | `tests/qml/test_reader_chapters.py::test_panel_buttons_take_tab_focus_and_activate_with_return`, `tests/qml/test_reader_strip.py::test_reading_keys_on_a_retry_button_read` |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_reading_inputs_after_a_reveal`, `test_real_progress_after_a_reveal_still_reads`, `test_a_reveal_voids_a_waiting_wheel_check` | `tests/qml/test_reader_chapters.py::test_tab_onto_the_strip_panel_shows_it_without_reading`, `test_reader_chapters_vm.py::test_the_readers_own_move_to_the_end_never_marks` (a reveal is the reader's own move; a forward key after it reads) |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_a_reveal_never_starts_the_autosave` | `test_reader_vm.py::test_only_the_users_moves_start_the_autosave`, `reader/test_window_boundary.py::test_reveal_makes_the_smallest_move` |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_focus_for_another_reason_does_not_scroll` | not applicable: the strip does not scroll to a focused item by itself; only `reveal` moves it (S57) |
| `pages/test_reader_boundary.py::TestFocusIsNotReading::test_paged_panel_and_retry_focus_change_nothing` | `tests/qml/test_reader_chapters.py::test_leaving_a_paged_panel_parks_on_the_page`, `tests/qml/test_reader_strip.py::test_reading_keys_on_a_retry_button_read` |
| `pages/test_reader_boundary.py::TestRightEdgeOnEntry::test_entry_reaches_the_right_edge`, `test_other_cases_are_left_alone` | `reader/test_paged.py::test_the_reading_corner` (right to left starts at the right edge; left to right at the left) |
| `pages/test_reader_lazy_loading.py::TestReaderLazyLoading::test_zoom_resizes_continuous_pages_in_place` | `reader/test_window_zoom.py::test_zoom_burst_keeps_pixels_and_asks_once_after`, `tests/qml/test_reader_zoom.py::test_ctrl_wheel_zooms_at_the_pointer` |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_close_with_a_lane_render_past_the_bounds_keeps_the_chapter`, `test_close_while_a_pdf_page_copies_keeps_the_chapter`, `test_close_with_a_stuck_decode_keeps_the_chapter` | `reader/test_removal.py::test_close_with_a_file_in_use_keeps_it_and_says_so` |
| `pages/test_reader_lazy_loading.py::TestRemoveAfterReadWithLazyPages::test_revisit_after_zoom_renders_until_the_chapter_is_left`, `test_reopening_a_queued_chapter_keeps_it_until_left_again` | `reader/test_removal.py::test_a_chapter_opened_again_keeps_its_file`, `reader/test_session.py::test_reopening_the_finished_chapter_keeps_it` |
| `pages/test_reader_lazy_loading.py::TestChapterRemovedRefresh::test_visible_detail_refreshes_hero_and_list` | `test_detail_vm.py::test_an_event_for_this_series_schedules_one_refresh` |
| `pages/test_reader_lazy_loading.py::TestChapterRemovedRefresh::test_library_schedules_its_refresh` | `test_library_vm.py::test_each_event_schedules_one_refresh` (`chapter_removed` among the events) |
| `pages/test_reader_lazy_loading.py::TestGeometryNeverReads::test_switching_onto_an_unread_tall_last_page_marks_nothing`, `test_growing_the_window_at_the_end_marks_nothing`, `test_zooming_out_at_the_end_marks_nothing_until_forward`, `test_chapter_that_fits_after_zoom_out_needs_a_forward_action` | `test_reader_chapters_vm.py::test_the_readers_own_move_to_the_end_never_marks`, `test_a_zoom_that_shows_the_end_never_marks`, `test_a_forward_key_and_wheel_mark_with_the_end_on_screen` |
| `pages/test_reader_lazy_loading.py::TestGeometryNeverReads::test_forward_key_waits_for_a_pending_restore` | `reader/test_window_boundary.py::test_nothing_is_read_while_restoring_or_without_a_layout`, `test_reader_chapters_vm.py::test_the_check_waits_for_the_layout_and_the_chapter` |
| `pages/test_reader_lazy_loading.py::TestGeometryNeverReads::test_relayout_at_the_start_keeps_the_top` | `tests/qml/test_reader_strip.py::test_a_resize_keeps_the_page_at_the_top`, `reader/test_window.py::test_a_start_at_the_top_is_no_restore` |
| `pages/test_reader_lazy_loading.py::TestReadRule::test_restore_never_marks_read` | `test_reader_chapters_vm.py::test_a_restored_place_is_not_marked_on_opening` |
| `pages/test_reader_lazy_loading.py::TestReadRule::test_unread_end_keeps_its_place`, `test_unread_last_view_keeps_its_place` | `test_reader_seek_vm.py::test_continuous_jump_to_the_end_leaves_it_unread`, `test_paged_jump_to_the_last_view_leaves_it_unread`, `reader/test_session.py::test_leaving_another_open_and_shutdown_save_the_chapter_left` |
| `pages/test_reader_lazy_loading.py::TestReadRule::test_one_view_paged_chapter_is_read_on_opening` | `test_reader_chapters_vm.py::test_a_single_view_chapter_marks_on_opening` |
| `pages/test_reader_lazy_loading.py::TestReadRule::test_reading_to_the_end_leaves_no_position`, `test_leaving_from_the_last_view_clears_the_position` | `reader/test_session.py::test_nothing_is_saved_while_restoring_read_or_without_pages`, `tests/qml/test_reader_strip.py::test_the_place_is_saved_on_leaving_and_cleared_at_the_top` |
| `pages/test_reader_lazy_loading.py::TestReadRule::test_continuous_marks_read_once_at_the_last_page_bottom` | `test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once`, `reader/test_layout.py::TestStrip::test_page_end_is_where_the_last_page_meets_the_window_bottom` |
| `pages/test_reader_lazy_loading.py::TestReadIntent::test_wiggle_back_to_the_same_value_marks_nothing`, `test_wheel_up_marks_nothing`, `test_drag_at_the_bound_marks_nothing_down_key_does`, `test_restored_end_wheel_up_and_back_then_wheel_down`, `test_relayout_restarts_the_furthest_point` | `test_reader_chapters_vm.py::test_the_readers_own_move_to_the_end_never_marks` (back and forth below the furthest point marks nothing), `test_a_forward_key_and_wheel_mark_with_the_end_on_screen`, `test_arming_is_dropped` |
| `pages/test_reader_lazy_loading.py::TestReadIntent::test_short_forward_drag_past_the_furthest_point_reads`, `test_reading_forward_reads_once` | `test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once` |
| `pages/test_reader_open.py::TestFilesInUse::test_the_finished_chapter_goes_before_the_next_is_indexed` | `reader/test_session.py::test_the_next_chapter_queues_the_finished_one`, `reader/test_removal.py::test_leaving_removes_at_the_first_idle_tick` |
| `pages/test_reader_open.py::TestFilesInUse::test_a_reopened_chapter_is_kept_while_its_index_job_reads_it` | `reader/test_removal.py::test_a_chapter_opened_again_keeps_its_file`, `test_removal_waits_for_a_running_decode` |
| `pages/test_reader_open.py::TestBodyDisposal::test_a_long_body_goes_a_batch_per_turn`, `test_a_small_body_goes_at_once`, `test_a_body_being_deleted_never_reaches_the_reader`, `test_close_during_a_disposal_stops_it` | retired: the widget reader deleted the widgets of the chapter it left a batch per turn; the Qt Quick strip keeps and reuses its items (`tests/qml/test_reader_strip.py::test_scrolling_moves_the_kept_items`) |
| `pages/test_reader_open.py::TestBodyDisposal::test_bodies_go_in_order_and_only_the_last_chapter_shows`, `test_leaving_during_a_disposal` | `reader/test_session.py::test_three_in_a_row_open_the_last`, `test_leaving_while_opening_changes_nothing_later` |
| `pages/test_reader_open.py::TestBodyDisposal::test_focus_after_next_stays_on_the_page` | `tests/qml/test_reader_chapters.py::test_a_click_on_the_next_button_leaves_focus_on_the_page`, `test_panel_buttons_take_tab_focus_and_activate_with_return` |
| `pages/test_reader_open.py::TestBodyDisposal::test_a_restore_lands_the_same_during_a_disposal` | `reader/test_session.py::test_open_reads_the_saved_place`, `tests/qml/test_reader_strip.py::test_a_chapter_reopens_where_it_was_left` |
| `pages/test_reader_open.py::TestAfterASlowOpen::test_an_unread_end_is_restored_and_stays_unread` | `reader/test_session.py::test_a_slow_chapter_says_so_and_opens_when_indexed`, `test_reader_chapters_vm.py::test_a_restored_place_is_not_marked_on_opening` |
| `pages/test_reader_open.py::TestAfterASlowOpen::test_a_paged_chapter_says_its_direction` | `test_reader_vm.py::test_paged_open_and_direction_change_show_the_notice` |
| `pages/test_reader_open.py::TestChromePrebuild::test_a_new_window_arms_it_and_closing_stops_it`, `test_the_window_fixture_leaves_it_off`, `test_it_builds_the_chrome_and_nothing_else`, `test_a_first_open_after_it_uses_that_chrome`, `test_an_open_before_it_leaves_it_nothing_to_do`, `test_it_waits_for_the_window_on_screen`, `test_a_theme_change_before_the_first_open_retints_it`, `test_shutdown_before_it_builds_nothing` | retired: the widget reader built its bars ahead of the first open, a widget start-up cost; the Qt Quick reader page is built for each visit (`tests/qml/test_navigation.py::test_reader_is_built_for_each_visit`) |
| `pages/test_reader_seek.py::TestTravel::test_backward_turns_lead_the_prefetch_behind` | `reader/test_window.py::test_travel_backward_flips_the_plan_and_the_ends_stop`, `reader/test_layout.py::TestStrip::test_prefetch_follows_the_direction_of_travel` |
| `pages/test_reader_strip_fill.py::test_the_strip_constants` | retired: the widget strip's build and fill constants; the Qt Quick strip keeps a window of pages: `reader/test_window.py::test_open_decodes_only_the_window_visible_first` |
| `pages/test_settings_trackers.py::test_the_tab_shows_each_connection_state` | `test_trackers_vm.py::test_rows_when_nothing_is_connected`, `test_a_connected_row`, `test_a_row_that_needs_a_new_sign_in`, `tests/qml/test_settings_trackers.py::test_the_tab_loads_with_its_sections` |
| `pages/test_settings_trackers.py::test_names_buddies_and_tab_order` | `tests/qml/test_settings_trackers.py::test_the_tab_walk_closes_on_the_trackers_tab`, `tests/qml/test_settings_frame.py::test_fields_carry_their_labels_as_accessible_names` |
| `pages/test_settings_trackers.py::test_save_writes_the_ids_and_never_an_invalid_one` | `test_settings_trackers.py::test_writing_ids`, `test_a_typed_id_that_fails_its_check_stops_the_save` |
| `pages/test_settings_trackers.py::test_connect_needs_a_saved_id_and_no_account_job` | `test_tracker_connect.py::test_with_a_usable_id_a_connect_starts_on_intro`, `test_trackers_vm.py::test_another_sign_in_in_progress_is_a_toast` |
| `pages/test_settings_trackers.py::test_sending_counts_and_only_the_latest_status_answer` | `test_trackers_vm.py::test_only_the_latest_status_answer_is_applied`, `test_sending_shows_a_line_until_it_finishes` |
| `test_accessibility_names.py::TestSidebar::test_nav_names_have_no_icon_padding`, `TestSettings::test_tab_names_have_no_icon_padding` | retired: the padding was in the widget labels' text; QML names are set apart from it: `tests/qml/test_title_bar.py::test_names_for_assistive_tech` |
| `test_accessibility_names.py::TestCards::test_manga_row_named_by_title`, `test_manga_row_without_a_source`, `TestLibrary::test_grid_cards_are_named` | `tests/qml/test_library_shelf.py::test_accessible_names`, `test_library_model.py::test_build_row_fills_every_role`, `tests/qml/test_library_tools.py::test_list_row_without_a_source_says_so` |
| `test_accessibility_names.py::TestCards::test_continue_card_named_by_title` | `tests/qml/test_library_home.py::test_the_hero_cover_is_named_by_its_series` (new) |
| `test_accessibility_names.py::test_detail_remove_says_which_manga` | `tests/qml/test_detail_page.py::test_remove_says_which_series_it_removes` (new) |
| `test_accessibility_names.py::test_source_checkboxes_are_named` | `tests/qml/test_sources_grid.py::test_a_tile_is_named_by_its_domain` |
| `test_accessibility_names.py::test_download_row_cancel_and_progress_are_named` | `tests/qml/test_downloads_page.py::test_a_row_and_its_button_are_named` |
| `test_accessibility_names.py::TestReader::test_layout_buttons_are_named`, `test_current_layout_is_described`, `test_zoom_and_progress_are_named`, `test_navigation_buttons_are_named` | `tests/qml/test_reader_paged.py::test_the_bars_controls_are_named_for_assistive_tech` (new) |
| `test_accessibility_names.py::TestReader::test_reader_page_name_follows_the_position`, `test_page_name_is_set_once_per_change` | `test_reader_seek_vm.py::test_the_page_name_follows_the_place` |
| `test_accessibility_names.py::TestSettings::test_fields_are_named_by_their_label`, `test_combo_boxes_publish_their_purpose` | `tests/qml/test_settings_frame.py::test_fields_carry_their_labels_as_accessible_names` |
| `test_accessibility_names.py::TestSettings::test_cron_time_keeps_disabled_reason_description` | not applicable: without a system scheduler the Qt Quick tab keeps the time usable (an in-app daily check runs) and says so in its hint: `test_settings_advanced.py::test_schedule_hints`, `test_daily_check.py::test_inactive_where_the_system_scheduler_is_supported` |
| `test_app_download_batches.py::test_one_summary_one_detailed_error_no_per_chapter_entries`, `test_failures_past_five_are_counted_not_listed`, `test_all_cancelled_posts_nothing`, `test_deferral_is_not_the_end`, `test_a_terminal_event_counts_once`, `test_single_chapter_keeps_its_ordinary_notification`, `test_older_attempt_changes_no_batch_badge_or_notification`, `test_terminal_event_before_its_attempt_is_added`, `test_an_attempt_has_one_owner`, `test_old_attempt_settles_its_own_batch_not_the_replacement`, `test_repeat_after_the_batch_is_gone_does_nothing`, `test_early_success_in_a_multi_chapter_batch_only_in_the_summary`, `test_lone_download_ending_during_an_admission_keeps_its_notification`, `test_replacement_admitted_before_its_events_protects_the_badge`, `test_ended_attempts_are_bounded`, `test_events_without_an_attempt_keep_their_old_handling` | the tests of the same names in `test_batches.py` |
| `test_app_kindle_notifications.py::TestKindleSkippedNotification::test_adds_warning_with_title_chapter_and_reason`, `test_archive_reason_is_shown`, `TestKindleSentNotification::test_sent_without_delete_is_unchanged`, `test_sent_and_deleted`, `test_sent_but_delete_failed_is_a_warning_with_details` | the tests of the same names in `test_controller_events.py` |
| `test_app_state_flush.py::TestClose::test_a_failed_save_keeps_the_window_open_and_close_retries`, `test_a_hung_save_keeps_the_window_open_and_close_retries` | `test_close_flow.py::test_settings_that_cannot_be_saved_keep_it_open_and_a_new_close_retries`, `test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it` |
| `test_app_state_flush.py::TestClose::test_a_state_that_could_not_be_loaded_closes_without_writing` | `test_close_flow.py::test_a_state_that_did_not_load_is_neither_saved_nor_asked_about`, `test_controller.py::test_shutdown_skips_the_save_when_the_state_did_not_load` |
| `test_app_state_flush.py::TestClose::test_a_failure_only_in_the_final_save_is_reported_and_closes` | `test_close_flow.py::test_a_failed_last_save_is_recorded`, `test_close_wiring.py::test_a_failed_last_save_is_told_with_the_chosen_text` |
| `test_app_state_flush.py::TestCloseWaitsForTransactions::test_a_transaction_holding_the_state_refuses_the_close`, `test_the_final_save_waits_for_a_transaction_begun_while_closing`, `test_the_final_save_gives_up_on_a_transaction_that_outlasts_it` | kept for the state: `tests/unit/test_state_persistence.py::TestDrainWaitsForTheStateLock::test_the_drain_gives_up_on_a_held_transaction_and_starts_nothing`, `test_a_transaction_ending_inside_the_wait_is_on_disk_after_it`; the close: `test_close_flow.py::test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it`, `test_controller.py::test_shutdown_gives_up_after_the_wait` |
| `test_app_state_flush.py::TestCloseWithoutSaving::test_a_failed_settings_save_keeps_the_window_open_by_default`, `test_closing_without_saving_the_settings_goes_on_with_the_close` | `test_close_flow.py::test_settings_that_cannot_be_saved_keep_it_open_and_a_new_close_retries`, `test_close_without_saving_the_settings_goes_on_without_asking_again` |
| `test_app_state_flush.py::TestCloseWithoutSaving::test_closing_without_saving_the_state_goes_on_with_the_close`, `test_the_close_question_keeps_memanga_open_unless_asked_to_close` | `test_close_flow.py::test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it`, `test_close_wiring.py::test_no_chapter_goes_to_the_trash_after_close_without_saving` |
| `test_cover_fallback_policy.py::TestStartupBackfill::test_allowed_backfills`, `test_blocked_does_nothing` | `test_covers.py::test_backfill_looks_up_titles_without_a_cover`, `test_backfill_does_nothing_when_blocked` |
| `test_cover_fallback_policy.py::TestBrokenCoverRepair::test_allowed_repairs`, `test_blocked_does_nothing` | `test_covers.py::TestCoverLoadFailedFallback::test_dead_library_url_replaced`, `test_the_repair_is_skipped_when_the_lookup_is_not_allowed` |
| `test_cover_fallback_policy.py::TestRevokedDuringBackfill::test_revoked_while_queued`, `test_revoked_between_titles` | `test_covers.py::test_a_backfill_waiting_its_turn_stops_when_the_lookup_is_turned_off`, `test_a_backfill_stops_between_titles_when_the_lookup_is_turned_off` (new) |
| `test_cover_fallback_policy.py::TestRevokedDuringRepair::test_revoked_while_queued`, `test_revoked_between_titles` | `test_covers.py::test_a_repair_waiting_its_turn_stops_and_is_forgotten_when_the_lookup_is_turned_off`, `test_a_repair_stops_between_titles_when_the_lookup_is_turned_off` (new) |
| `test_first_run.py::TestSettingsBrowserSection::test_status_follows_what_launch_found`, `test_failed_install_from_settings_keeps_the_status` | `test_browser_install_vm.py::test_probe_once_sets_the_status_once`, `test_the_probe_keeps_its_whole_result_and_says_when_it_is_in`, `test_a_failure_shows_the_error_opens_the_log_and_notifies` |
| `test_first_run.py::TestBrowserInstallCanBeSkipped::test_installed_browsers_ask_nothing`, `test_browsers_found_later_clear_the_skip` (they check the widget start's browser question, which goes with it) | `test_first_run_vm.py::test_found_components_ask_nothing_and_forget_a_skip`, `test_browser_install_vm.py::test_a_probe_that_finds_the_components_forgets_the_skip` |
| `test_keyboard_navigation.py::TestKeyHelpers::test_activation_keys` | `tests/qml/test_buttons.py::test_pill_click_space_return`, `tests/qml/test_icons.py::test_icon_button_click_space_return_enter` |
| `test_keyboard_navigation.py::TestCardsAnswerKeys::test_theme_card_picks_theme` | `tests/qml/test_settings_general.py::test_a_theme_card_switches_the_theme_at_once_and_marks_itself` |
| `test_keyboard_navigation.py::TestModeDropdownKeyboard::test_triggering_an_item_picks_it`, `test_focused_item_is_highlighted` | `tests/qml/test_menu.py::test_down_up_move_the_highlight_and_skip_sections`, `test_return_triggers_the_highlighted_item_and_closes` |
| `test_keyboard_navigation.py::TestInputModality::test_tracks_last_input`, `test_never_consumes_events`, `TestFocusMarker::test_keyboard_focus_marks_visible`, `test_focus_with_no_previous_widget_follows_last_input`, `test_pointer_focus_marks_hidden`, `test_focus_given_for_the_user_follows_last_input`, `test_mouse_focus_marks_hidden`, `test_non_buttons_are_left_alone`, `test_window_installs_marker`, `TestFocusRingStyles::test_rings_are_keyboard_only_and_cover_variants`, `test_ring_room_is_reserved_so_labels_do_not_move` | retired: the widget focus marker and its style sheet rings; QML controls show the ring from the focus reason: `tests/qml/test_buttons.py::test_focus_ring_shows_for_tab_focus_only`, `test_focus_ring_does_not_change_the_control_size`, `tests/qml/test_navigation.py::test_pointer_driven_change_gives_no_ring`, `tests/qml/test_input_controls.py::test_text_field_ring_shows_for_any_focus_reason` |
| `test_keyboard_navigation.py::test_first_focusable_skips_scroll_areas_and_labels`, `test_scrolled_out_controls_are_not_first`, `test_first_focusable_uses_reading_order_not_creation_order`, `test_handoff_runs_after_the_pages_own_posted_events` | `tests/qml/test_navigation.py::test_focus_follows_into_the_new_page_when_it_was_in_the_old_one`, `test_two_quick_changes_hand_focus_to_the_last_page`, `tests/qml/test_library_home.py::test_focus_following_into_the_library_lands_on_the_hero`, `tests/qml/test_detail_page.py::test_keyboard_opening_focuses_the_read_button` |
| `test_keyboard_navigation.py::test_page_scroll_areas_are_not_tab_stops` | `tests/qml/test_page_scroller.py::test_scroller_is_not_a_tab_stop`, `tests/qml/test_input_controls.py::test_scroll_bar_is_never_a_tab_stop` |
| `test_keyboard_navigation.py::test_search_bar_shows_focus_of_its_borderless_field` | `tests/qml/test_input_controls.py::test_text_field_ring_shows_for_any_focus_reason` |
| `test_keyboard_navigation.py::TestModalFocus::test_tab_order_follows_the_layout` | `tests/qml/test_dialog_host.py::test_tab_stays_inside_the_dialog`, `tests/qml/test_add_manga_dialog.py::test_tab_order` |
| `test_keyboard_navigation.py::TestModalFocus::test_foot_buttons_get_an_unclipped_ring` | `tests/qml/test_buttons.py::test_focus_ring_does_not_change_the_control_size` |
| `test_keyboard_navigation.py::TestShortcuts::test_find_focuses_the_filter` | `tests/qml/test_library_shelf.py::test_ctrl_f_focuses_the_filter` |
| `test_keyboard_navigation.py::TestShortcuts::test_back_on_detail_returns_to_library` | `tests/qml/test_navigation.py::test_back_link_on_detail_returns_to_the_library`, `tests/qml/test_detail_page.py::test_back_link_and_shortcut` |
| `test_keyboard_navigation.py::TestShortcuts::test_ctrl_comma_opens_settings` | `tests/qml/test_navigation.py::test_shortcuts_change_pages` |
| `test_keyboard_navigation.py::TestReaderKeys::test_ctrl_0_resets_zoom`, `test_plain_0_does_not_reset_zoom` | `test_reader_vm.py::test_the_zoom_keys`, `tests/qml/test_reader_zoom.py::test_the_zoom_keys_on_the_page_and_on_a_bar_control` |
| `test_keyboard_navigation.py::TestReaderKeys::test_continuous_page_keys_scroll` | `test_reader_vm.py::test_reading_keys_scroll_the_strip_as_the_users_move` |
| `test_keyboard_navigation.py::TestReaderKeys::test_clicks_leave_focus_on_the_page` | `tests/qml/test_reader_chapters.py::test_a_click_on_the_next_button_leaves_focus_on_the_page`, `tests/qml/test_reader_view_menu.py::test_choosing_with_the_pointer_applies_and_leaves_focus_on_the_page` |
| `test_network_status.py::TestAppNetworkCheckSetting::test_disabled_check_never_starts_monitor` | `test_controller.py::test_start_starts_the_network_only_when_enabled` |
| `test_network_status.py::TestAppNetworkCheckSetting::test_default_starts_monitor_with_configured_hosts`, `test_all_invalid_hosts_probe_nothing_and_say_so` | `test_launch_backend.py::test_the_monitor_gets_the_configured_hosts_only` (new), `test_a_bad_check_host_is_logged`, `test_settings_advanced.py::test_network_hint` |
| `test_qt_fixtures.py::test_a_retired_window_is_deleted_although_still_referenced`, `test_closed_main_windows_do_not_accumulate` | retired: they check the fixtures of the widget window, which go with it |
| `test_tracker_accounts.py::test_a_new_connection_gets_its_own_sign_in_notice_naming_settings` | `test_controller_trackers.py::test_account_change_forgets_the_sign_in_notice_and_drains_on_connect`, `test_tracker_notices_are_recorded_and_toasted` |
| `test_tracker_accounts.py::test_a_disconnect_whose_state_save_fails_after_the_tokens_went_claims_nothing` | the service part stays in `tests/unit/gui/test_tracker_accounts.py`; the dialog: `test_tracker_connect.py::test_a_failed_disconnect_asks_again` |
| `test_cache.py::TestPlaceholder::test_returns_pixmap_for_size`, `test_cached_per_size`, `TestPlaceholderIdentity::test_placeholder_is_recognised`, `test_real_cover_is_not_a_placeholder`, `test_placeholder_follows_the_theme` | retired with the cover cache's placeholder, which only the widget pages drew; Qt Quick draws its own: `tests/qml/test_cover.py::test_placeholder_loads_from_a_file_with_bands_and_round_corners`, `test_the_theme_changes_tint_and_placeholder`, `test_an_unknown_key_keeps_the_placeholder` |
| `test_launch_gui_state.py::test_window_keeps_passed_config_and_state` | retired: it built the widget window; the Qt Quick start gets the same objects: `tests/unit/gui/test_launch_gui_state.py::test_passed_objects_reach_the_window`, `test_cli_explicit_dir_reaches_the_window` |

Tests of shared code leave the widget test files, unchanged but for their
imports. The page file classes of `pages/test_reader_lazy_loading.py`
(`TestIndexing`, `TestRenderPage`, `TestPagePixelLimit`, `TestPixmapCache`,
`TestPageLoader`) are in `reader/test_page_files.py`, and its PDF classes
(`TestPdfFallback`, `TestPdfDocumentHold`, `TestPdfRenderLane`) are in
`reader/test_page_files_pdf.py`. The installer classes of
`components/test_firefox_install_dialog.py` (`TestStreamingInstaller`,
`TestCheckPlaywrightBrowsers`, `TestResolveInstallStrategies`) are in
`tests/unit/gui/test_playwright_install.py`. The tests that compared a value
with the widget interface's (`test_strings.py`, `test_errors.py`,
`test_source_defaults.py`, `test_first_run_core.py`) and
`tests/unit/gui/test_tracker_import_requests.py` keep that interface's
values as literals.

With the widget interface removed, the app has one start path. The tests
of the interface switch and of the hand-over to the widgets go:

| Removed test | Counterpart |
|---|---|
| `test_ui_switch.py::test_qml_is_the_default`, `test_widgets_are_chosen_by_the_variable`, `test_other_values_keep_qml` | retired: there is no choice left; `test_layering.py::test_no_interface_switch_is_left` |
| `test_ui_switch.py::test_qt_quick_runs_none_of_the_widget_steps` | `test_launch_gui.py::test_the_steps_run_in_order` |
| `test_ui_switch.py::test_qt_quick_that_cannot_start_hands_over_to_the_widgets`, `test_the_fallback_logs_the_hand_over` | `test_launch_gui.py::test_a_window_that_cannot_open_is_said_once_and_exits_1`, `test_the_message_names_the_folder_with_the_log` |
| `test_ui_switch.py::test_the_widget_interface_starts_as_before` | retired with the widget interface |

`tests/unit/gui/test_launch_gui_state.py::test_passed_objects_reach_the_window`
now runs on the Qt Quick start. The cover cache has no placeholder:
`tests/unit/gui/test_cache.py::TestGetCover::test_returns_placeholder_for_none_url`
is `test_returns_nothing_for_none_url`, and a cover still on its way is
None. `test_layering.py` checks that the widget packages are gone, that
nothing imports or names them, and that only the start path, the Qt Quick
start and the file pickers use Qt Widgets.

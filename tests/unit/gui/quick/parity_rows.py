"""Every interface feature of the desktop app and the tests that guard it.

Keys are neutral row labels, grouped by area: SH shell, FR first run, LB
library, DT series detail, DG add manga, SR search, DL downloads, SO
sources, NT notifications, ST settings, TR trackers, RD reader, KB
keyboard, A11Y assistive technology, TH theme, MO features first drawn
for the new look. A value is a tuple of test node ids, or the reason
a row has no test (dropped, or never a feature). The check is in
``test_parity_rows.py``.
"""

ROWS: dict[str, tuple[str, ...] | str] = {
    "SH01": (
        "tests/qml/test_shell_smoke.py::test_window_size_and_minimum",
        "tests/qml/test_shell_smoke.py::test_window_title_carries_the_version",
    ),
    "SH02": (
        "tests/qml/test_title_bar.py::test_five_tabs_in_order_with_their_labels",
        "tests/qml/test_navigation.py::test_shortcuts_change_pages",
        "tests/unit/gui/quick/test_nav.py::test_open_detail_keeps_the_library_tab",
    ),
    "SH03": (
        "tests/qml/test_shell_smoke.py::test_brand_is_the_serif_wordmark",
        "tests/qml/test_shell_smoke.py::test_window_title_carries_the_version",
    ),
    "SH04": (
        "tests/unit/gui/quick/test_shell_vm.py::test_status_follows_the_automatic_check",
        "tests/unit/gui/quick/test_shell_vm.py::test_next_check_without_a_time_reads_as_off",
    ),
    "SH05": (
        "tests/unit/gui/quick/test_shell_vm.py::test_check_now_starts_without_a_toast",
        "tests/qml/test_shell_status.py::test_indicator_click_and_return_and_names",
    ),
    "SH06": (
        "tests/unit/gui/quick/test_shell_vm.py::test_unread_and_bell_label_follow_notifications",
        "tests/qml/test_shell_status.py::test_downloads_badge_and_its_name",
    ),
    "SH07": (
        "tests/qml/test_title_bar.py::test_add_button_emits_add_requested",
        "tests/qml/test_add_manga_dialog.py::test_typing_an_address_shows_the_callout",
    ),
    "SH08": (
        "tests/qml/test_shell_status.py::test_offline_strip",
        "tests/qml/test_shell_status.py::test_offline_strip_is_hidden_on_the_reader",
    ),
    "SH09": (
        "tests/unit/gui/quick/test_controller_events.py::test_network_recovery_toasts_arms_the_drain_and_signals",
        "tests/unit/gui/quick/test_controller.py::test_start_starts_the_network_only_when_enabled",
    ),
    "SH10": (
        "tests/unit/gui/quick/test_controller.py::test_pump_timer_interval",
        "tests/unit/gui/quick/test_controller.py::test_tick_handles_at_most_the_cap",
    ),
    "SH11": (
        "tests/unit/gui/quick/test_controller_flush.py::test_flush_timer_runs_every_five_seconds_after_start",
        "tests/unit/gui/quick/test_controller_flush.py::test_shutdown_stops_the_flush_timer_before_the_final_save",
    ),
    "SH12": (
        "tests/unit/gui/quick/test_auto_check.py::test_start_with_auto_check_off_arms_nothing",
        "tests/unit/gui/quick/test_auto_check.py::test_network_recovery_through_the_controller_arms_the_check",
    ),
    "SH13": (
        "tests/unit/gui/quick/test_covers.py::test_a_failed_cover_is_not_ready",
        "tests/unit/gui/quick/test_covers.py::test_fetch_requests_reach_the_worker",
        "tests/unit/gui/quick/test_covers.py::test_backfill_looks_up_titles_without_a_cover",
    ),
    "SH14": (
        "tests/unit/gui/quick/test_batches.py::test_older_attempt_changes_no_batch_badge_or_notification",
        "tests/unit/gui/quick/test_batches.py::test_early_success_in_a_multi_chapter_batch_only_in_the_summary",
    ),
    "SH15": (
        "tests/unit/gui/quick/test_new_chapters.py::test_threshold_marks_earlier_chapters_read_elsewhere",
        "tests/unit/gui/quick/test_new_chapters.py::test_auto_batch_clears_the_badge_when_all_members_saved",
    ),
    "SH16": (
        "tests/unit/gui/quick/test_controller_events.py::test_check_complete_is_ignored_while_closing",
        "tests/unit/gui/quick/test_controller_events.py::TestCheckError::test_full_error_kept_as_details",
        "tests/unit/gui/quick/test_controller_events.py::test_source_hold_notifies_and_toasts",
    ),
    "SH17": (
        "tests/unit/gui/quick/test_controller_events.py::TestKindleSentNotification::test_sent_and_deleted",
        "tests/unit/gui/quick/test_controller_events.py::TestKindleSkippedNotification::test_archive_reason_is_shown",
        "tests/unit/gui/quick/test_controller_events.py::TestKindleError::test_send_failure_is_notified_with_details",
    ),
    "SH18": (
        "tests/unit/gui/quick/test_controller_trackers.py::test_finished_job_arms_the_retry_timer",
        "tests/unit/gui/quick/test_controller_trackers.py::test_shutdown_stops_the_tracker_timers",
    ),
    "SH19": (
        "tests/unit/gui/quick/test_source_defaults.py::TestFreshInstallUnaffected::test_seeding_keeps_a_list_saved_before_first_launch",
        "tests/unit/gui/quick/test_source_list.py::test_the_first_change_seeds_the_default_selection_first",
    ),
    "SH20": (
        "tests/qml/test_toast_host.py::test_toast_shows_text_bottom_centre",
        "tests/unit/gui/quick/test_toasts.py::test_unknown_kind_is_info",
        "tests/unit/gui/quick/test_toasts.py::test_second_toast_waits_then_shows_on_expire",
    ),
    "SH21": (
        "tests/unit/gui/quick/test_close_flow.py::test_download_work_is_asked_about_with_its_counts",
    ),
    "SH22": (
        "tests/unit/gui/quick/test_close_flow.py::test_settings_that_cannot_be_saved_keep_it_open_and_a_new_close_retries",
        "tests/unit/gui/quick/test_close_flow.py::test_close_without_saving_the_settings_goes_on_without_asking_again",
    ),
    "SH23": (
        "tests/unit/gui/quick/test_close_flow.py::test_the_reading_position_is_saved_between_the_two_saves_once",
        "tests/unit/gui/quick/test_close_flow.py::test_a_state_that_cannot_be_saved_asks_and_only_closing_marks_it",
    ),
    "SH24": (
        "tests/unit/gui/quick/test_close_flow.py::test_nothing_running_closes_on_the_first_request",
    ),
    "SH25": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_import_merge_reads_writes_reloads_and_toasts",
        "tests/unit/gui/quick/test_reload_views.py::test_no_view_model_refreshes_twice_for_one_reload",
        "tests/qml/test_reload.py::test_the_library_grid_follows_a_reload",
    ),
    "SH26": (
        "tests/qml/test_search_page.py::test_ctrl_k_from_the_library_focuses_the_field",
        "tests/qml/test_navigation.py::test_shortcuts_change_pages",
    ),
    "SH27": (
        "tests/qml/test_navigation.py::test_two_quick_changes_hand_focus_to_the_last_page",
        "tests/qml/test_navigation.py::test_focus_follows_into_the_new_page_when_it_was_in_the_old_one",
    ),
    "SH28": (
        "tests/unit/gui/quick/test_chrome_linux.py::test_linux_chrome_is_frameless_with_buttons_and_insets_while_windowed",
        "tests/qml/test_window_buttons.py::test_custom_mode_puts_three_buttons_at_the_right_edge",
    ),
    "SH29": (
        "tests/qml/test_page_scroller.py::test_content_is_centred_and_capped",
        "tests/qml/test_page_scroller.py::test_content_height_includes_the_paddings",
    ),
    "SH30": "dropped: the notifications page replaced the popup, which had no caller left",
    "SH31": "never a feature: there was no tray icon, no drag-and-drop and no saved window geometry",
    "FR01": (
        "tests/unit/test_optional_gui.py::test_launch_gui_without_qt_exits_with_install_command",
        "tests/unit/gui/test_launch_gui_state.py::test_launch_keeps_logging_set_up_by_the_caller",
    ),
    "FR02": (
        "tests/unit/gui/test_launch_gui_state.py::test_locked_config_dir_shows_error_and_loads_nothing",
        "tests/unit/gui/test_launch_gui_state.py::TestMoveRaceWithDirectGui::test_busy_platform_folder_shows_error_and_loads_nothing",
    ),
    "FR03": (
        "tests/unit/gui/test_launch_gui_state.py::test_broken_config_shows_error_instead_of_crashing",
        "tests/unit/gui/test_launch_gui_state.py::test_unloadable_state_shows_error_and_keeps_file",
    ),
    "FR04": (
        "tests/unit/gui/quick/test_first_run_core.py::test_the_plan_without_config_or_state",
        "tests/unit/gui/quick/test_first_run_core.py::test_the_plan_holds_what_applies_in_order",
    ),
    "FR05": (
        "tests/qml/test_download_location_dialog.py::test_browse_fills_the_field",
        "tests/unit/gui/quick/test_first_run_vm.py::test_browse_fills_the_field_and_clears_the_problem",
    ),
    "FR06": (
        "tests/unit/gui/quick/test_first_run_vm.py::test_found_components_ask_nothing_and_forget_a_skip",
        "tests/unit/gui/quick/test_first_run_vm.py::test_a_dialog_of_the_user_holds_the_next_step",
    ),
    "FR07": (
        "tests/unit/gui/test_main_entry.py::TestConfigureCaBundle::test_bundled_certifi_wins",
        "tests/unit/gui/test_main_entry.py::TestConfigurePlaywrightBrowsers::test_env_pinned_even_when_dir_missing",
        "tests/unit/gui/test_main_entry.py::test_runtime_log_rotates_instead_of_truncating",
        "tests/unit/gui/test_main_entry.py::test_verify_qml_exits_with_the_check_result",
    ),
    "FR08": (
        "tests/qml/test_import_entry_points.py::test_the_empty_shelf_card_opens_the_import",
        "tests/unit/gui/quick/test_library_home.py::test_first_launch_facts",
    ),
    "FR09": (
        "tests/unit/gui/quick/test_appearance.py::test_stored_theme_is_used",
        "tests/qml/test_theme_tokens.py::test_theme_choice_is_stored",
    ),
    "LB01": (
        "tests/qml/test_library_shelf.py::test_chips_filter_the_grid",
        "tests/qml/test_library_shelf.py::test_card_layout",
    ),
    "LB02": (
        "tests/qml/test_library_shelf.py::test_card_layout",
        "tests/unit/gui/quick/test_library_model.py::test_badge_text",
    ),
    "LB03": (
        "tests/unit/gui/quick/test_cover_maths.py::test_placeholder_bands",
        "tests/unit/gui/quick/test_cover_maths.py::test_placeholder_letter_only_in_the_middle",
        "tests/qml/test_cover.py::test_placeholder_loads_from_a_file_with_bands_and_round_corners",
    ),
    "LB04": (
        "tests/qml/test_library_tools.py::test_list_rows",
        "tests/qml/test_library_tools.py::test_list_row_without_a_source_says_so",
    ),
    "LB05": (
        "tests/qml/test_library_tools.py::test_sort_pill_and_menu",
        "tests/unit/gui/quick/test_library_vm.py::test_stored_sort_key_applies",
        "tests/unit/gui/quick/test_library_model.py::test_status_sort_follows_the_status_order",
    ),
    "LB06": (
        "tests/qml/test_library_shelf.py::test_chips_filter_the_grid",
        "tests/unit/gui/quick/test_library_vm.py::test_first_refresh_fills_the_model_by_title_and_counts_the_chips",
    ),
    "LB07": (
        "tests/qml/test_library_shelf.py::test_ctrl_f_focuses_the_filter",
        "tests/unit/gui/quick/test_library_vm.py::test_typing_again_restarts_the_filter_timer",
    ),
    "LB08": (
        "tests/qml/test_library_shelf.py::test_filter_field_no_matches_and_clear",
        "tests/unit/gui/quick/test_library_vm.py::test_no_matches_then_clear_filters",
    ),
    "LB09": (
        "tests/qml/test_library_shelf.py::test_page_loads_with_the_shelf_heading",
    ),
    "LB10": (
        "tests/unit/gui/quick/test_library_home.py::test_hero_is_the_series_read_last",
        "tests/qml/test_library_tools.py::test_right_click_opens_the_card_menu_at_the_pointer",
    ),
    "LB11": (
        "tests/unit/gui/quick/test_library_home.py::test_hero_line_without_a_page_position_uses_the_read_chapters",
        "tests/qml/test_library_home.py::test_hero_layout",
    ),
    "LB12": (
        "tests/qml/test_library_home.py::test_new_chapters_card",
        "tests/unit/gui/quick/test_library_home.py::test_a_downloaded_chapter_is_not_a_reading_position",
    ),
    "LB13": (
        "tests/qml/test_library_shelf.py::test_cards_open_the_detail_page",
    ),
    "LB14": (
        "tests/qml/test_library_tools.py::test_right_click_opens_the_card_menu_at_the_pointer",
    ),
    "LB15": (
        "tests/qml/test_shell_status.py::test_click_f5_and_ctrl_r_check_now",
        "tests/unit/gui/quick/test_shell_vm.py::test_check_now_starts_without_a_toast",
    ),
    "LB16": (
        "tests/unit/gui/quick/test_library_vm.py::test_each_event_schedules_one_refresh",
    ),
    "LB17": (
        "tests/unit/gui/quick/test_remove_series.py::test_library_counts_ignore_kept_history",
        "tests/unit/gui/quick/test_remove_series.py::test_default_keeps_history_and_files",
    ),
    "DT01": (
        "tests/qml/test_detail_page.py::test_back_link_and_shortcut",
        "tests/qml/test_navigation.py::test_back_link_on_detail_returns_to_the_library",
    ),
    "DT02": (
        "tests/qml/test_detail_page.py::test_the_top_follows_the_prototype",
    ),
    "DT03": (
        "tests/qml/test_detail_page.py::test_read_button",
    ),
    "DT04": (
        "tests/qml/test_detail_page.py::test_status_pills",
        "tests/unit/gui/quick/test_detail_vm.py::test_set_status",
    ),
    "DT05": (
        "tests/qml/test_detail_page.py::test_read_bar_segments",
        "tests/qml/test_detail_page.py::test_facts_in_three_cells",
        "tests/unit/gui/quick/test_detail_facts.py::test_facts",
    ),
    "DT06": (
        "tests/qml/test_detail_cards.py::test_sources_card",
        "tests/unit/gui/quick/test_detail_cards.py::test_source_pair",
    ),
    "DT07": (
        "tests/unit/gui/quick/test_primary_swap.py::test_make_primary_toasts_the_new_host",
        "tests/unit/gui/quick/test_primary_swap.py::test_the_card_offers_it_only_with_a_backup",
    ),
    "DT08": (
        "tests/unit/gui/quick/test_detail_cards.py::test_auto_records_the_start_before_the_mode",
        "tests/qml/test_detail_cards.py::test_mode_segmented_follows_the_view_model",
    ),
    "DT09": (
        "tests/unit/gui/quick/test_detail_cards.py::test_kindle_follows_the_scope_without_a_choice",
        "tests/qml/test_detail_cards.py::test_kindle_toggle",
    ),
    "DT10": (
        "tests/qml/test_detail_cards.py::test_layout_segmented",
        "tests/unit/gui/quick/test_detail_cards.py::test_set_layout",
    ),
    "DT11": (
        "tests/unit/gui/quick/test_tracker_links.py::test_linked_but_not_connected",
        "tests/unit/gui/quick/test_tracker_links.py::test_not_connected_and_not_linked_connects_first",
    ),
    "DT12": (
        "tests/unit/gui/quick/test_edit_series.py::test_title_problem_order",
        "tests/unit/gui/quick/test_edit_series.py::test_a_failed_rename_puts_the_title_back",
    ),
    "DT13": (
        "tests/unit/gui/quick/test_source_finder.py::test_search_uses_its_own_channel",
        "tests/unit/gui/quick/test_source_finder.py::test_no_sources_and_offline_say_so_and_search_nothing",
        "tests/unit/gui/quick/test_edit_series_vm.py::test_choose_source_writes_the_source_only",
    ),
    "DT14": (
        "tests/unit/gui/quick/test_remove_series.py::test_default_keeps_history_and_files",
        "tests/unit/gui/quick/test_remove_series.py::test_opt_in_deletes_history_but_not_files",
    ),
    "DT15": (
        "tests/qml/test_detail_swap_and_marks.py::test_remove_then_undo_shows_the_series_again",
        "tests/unit/gui/quick/test_remove_vm.py::test_undo_is_offered_for_every_removal",
    ),
    "DT16": (
        "tests/unit/gui/quick/test_detail_cards.py::test_check_now_on_an_auto_series",
        "tests/unit/gui/quick/test_detail_cards.py::test_check_now_offline",
    ),
    "DT17": (
        "tests/unit/gui/quick/test_chapters_vm.py::test_oldest_first_shows_every_row",
        "tests/unit/gui/quick/test_chapters_vm.py::test_a_new_series_starts_collapsed_and_newest_first",
        "tests/qml/test_chapter_list.py::test_sort_menu",
    ),
    "DT18": (
        "tests/qml/test_chapter_actions.py::test_chips",
        "tests/unit/gui/quick/test_chapter_actions.py::test_set_filter_rebuilds_from_the_cached_read",
    ),
    "DT19": (
        "tests/unit/gui/quick/test_chapter_rows.py::test_row_kinds",
        "tests/unit/gui/quick/test_chapter_rows.py::test_marks_and_weight",
        "tests/qml/test_chapter_list.py::test_row_kinds",
    ),
    "DT20": (
        "tests/unit/gui/quick/test_chapter_actions.py::test_retry_of_a_partial_and_a_failed_chapter",
        "tests/qml/test_chapter_actions.py::test_retry_on_failed_and_partial_rows",
    ),
    "DT21": (
        "tests/unit/gui/quick/test_chapters_vm.py::test_events_of_another_series_do_nothing",
        "tests/unit/gui/quick/test_chapters_vm.py::test_a_finished_download_changes_only_its_row",
    ),
    "DT22": (
        "tests/unit/gui/quick/test_chapters_vm.py::test_a_long_series_shows_the_latest_twelve",
        "tests/qml/test_chapter_list.py::test_collapsed_list",
        "tests/qml/test_chapter_list.py::test_footer_shows_all_and_fewer",
    ),
    "DT23": (
        "tests/qml/test_download_range.py::test_the_check_box_skips_chapters_on_this_device",
        "tests/unit/gui/quick/test_download_range.py::test_bounds_and_defaults",
    ),
    "DT24": (
        "tests/qml/test_download_range.py::test_quick_picks",
        "tests/unit/gui/quick/test_download_range.py::test_quick_picks",
    ),
    "DT25": (
        "tests/unit/gui/quick/test_download_range.py::test_quick_picks",
        "tests/unit/gui/quick/test_chapter_download.py::test_one_batch_for_the_request",
    ),
    "DT26": (
        "tests/unit/gui/quick/test_read_marks.py::test_undo_unmarks_exactly_the_newly_marked",
        "tests/qml/test_detail_swap_and_marks.py::test_mark_all_read_updates_the_rows_and_undo_brings_them_back",
    ),
    "DT27": (
        "tests/unit/gui/quick/test_admission.py::test_retry_failed_admission_queues_saved_chapters",
        "tests/unit/gui/quick/test_chapter_actions.py::test_retry_of_a_partial_and_a_failed_chapter",
    ),
    "DT28": (
        "tests/unit/gui/quick/test_detail_vm.py::test_an_event_for_this_series_schedules_one_refresh",
        "tests/unit/gui/quick/test_chapters_vm.py::test_changes_of_this_series_refresh_once_through_the_timer",
    ),
    "DT29": (
        "tests/qml/test_chapter_list.py::test_a_row_that_reads_online_opens_on_click",
        "tests/unit/gui/quick/reader/test_online.py::test_the_end_hint_says_the_next_reads_online",
    ),
    "DG01": (
        "tests/qml/test_add_manga_dialog.py::test_typing_an_address_shows_the_callout",
        "tests/qml/test_add_manga_dialog.py::test_add_is_disabled_until_the_address_is_supported",
        "tests/unit/gui/quick/test_add_manga_vm.py::test_unknown_url_does_not_show_callout",
    ),
    "DG02": (
        "tests/unit/gui/quick/test_add_manga_vm.py::test_prefill_from_a_search_result",
        "tests/qml/test_add_manga_dialog.py::test_add_from_a_search_row_is_prefilled",
    ),
    "DG03": (
        "tests/qml/test_add_by_name_dialog.py::test_choose_the_sources_myself_fills_the_link",
        "tests/qml/test_add_by_name_dialog.py::test_the_name_mode_starts_with_the_hint",
    ),
    "DG04": (
        "tests/unit/gui/quick/test_add_manga_vm.py::test_the_toast_action_opens_the_series",
        "tests/qml/test_toast_host.py::test_action_link_runs_the_callback_and_hides",
    ),
    "DG05": (
        "tests/qml/test_remove_dialog.py::test_esc_closes_and_focus_returns",
        "tests/qml/test_source_finder_dialog.py::test_esc_closes_the_finder_then_the_edit_dialog",
    ),
    "SR01": (
        "tests/qml/test_search_page.py::test_enter_searches_and_the_button_too",
        "tests/qml/test_search_page.py::test_ctrl_k_from_the_library_focuses_the_field",
    ),
    "SR02": (
        "tests/unit/gui/quick/test_search_vm.py::test_a_search_asks_the_enabled_sources",
        "tests/unit/gui/quick/test_search_vm.py::test_stale_results_are_dropped",
    ),
    "SR03": (
        "tests/qml/test_search_page.py::test_the_busy_state",
        "tests/unit/gui/quick/test_search_vm.py::test_the_summary_text",
    ),
    "SR04": (
        "tests/unit/gui/quick/test_search_vm.py::test_a_failed_source_offers_the_details",
        "tests/unit/gui/quick/test_search_vm.py::test_copy_puts_the_full_text_on_the_clipboard",
        "tests/qml/test_search_page.py::test_the_failure_panel",
    ),
    "SR05": (
        "tests/unit/gui/quick/test_search_vm.py::test_each_result_asks_for_its_chapter_count",
        "tests/unit/gui/quick/test_search_vm.py::test_a_chapter_count_fills_the_meta_of_its_row",
        "tests/qml/test_search_page.py::test_rows_follow_the_prototype",
    ),
    "SR06": (
        "tests/qml/test_search_page.py::test_offline_disables_the_button",
    ),
    "SR07": (
        "tests/qml/test_search_page.py::test_the_language_panel_opens_under_the_pill",
        "tests/qml/test_search_page.py::test_ticking_keeps_the_panel_open_and_updates_the_pill",
        "tests/unit/gui/quick/test_search_vm.py::test_ticked_languages_narrow_the_sources",
    ),
    "SR08": (
        "tests/qml/test_search_page.py::test_the_sources_pill_opens_sources",
    ),
    "SR09": (
        "tests/qml/test_search_page.py::test_recent_chips_show_when_idle_and_run",
        "tests/unit/gui/quick/test_search_vm.py::test_a_search_is_recorded_as_recent",
    ),
    "DL01": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_a_row_takes_the_library_cover_and_the_source",
        "tests/qml/test_downloads_page.py::test_a_running_row_shows_progress",
        "tests/unit/gui/quick/test_downloads_vm.py::test_many_events_cost_one_refresh",
    ),
    "DL02": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_queued_again_shows_waiting_without_old_pages",
        "tests/qml/test_downloads_page.py::test_up_next_and_hold_lines",
    ),
    "DL03": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_stopped_source_turns_the_button_into_resume",
        "tests/qml/test_downloads_page.py::test_resume_link_on_a_stopped_source",
        "tests/unit/gui/quick/test_downloads_vm.py::test_held_and_stopped_rows_follow_the_worker",
    ),
    "DL04": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_cancel_all_drops_queued_flags",
        "tests/unit/gui/quick/test_downloads_vm.py::test_live_work_keeps_cancel_all",
        "tests/qml/test_downloads_page.py::test_cancel_all_opens_the_confirm_dialog",
    ),
    "DL05": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_older_attempt_events_leave_the_new_row",
        "tests/unit/gui/quick/test_downloads_vm.py::test_cancel_of_an_earlier_attempt_keeps_the_new_row",
        "tests/unit/gui/quick/test_batches.py::test_older_attempt_changes_no_batch_badge_or_notification",
    ),
    "DL06": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_a_saved_row_moves_after_its_delay",
        "tests/unit/gui/quick/test_downloads_vm.py::test_completion_timer_does_not_move_a_restarted_row",
    ),
    "DL07": (
        "tests/unit/gui/quick/test_download_history.py::test_history_shows_kindle_and_deletion_status",
        "tests/qml/test_downloads_history.py::test_a_saved_row_offers_read",
    ),
    "DL08": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_failed_rows_dismiss_and_clear_keep_their_records",
        "tests/unit/gui/quick/test_download_history.py::test_retry_failed_button_follows_the_records",
        "tests/qml/test_downloads_history.py::test_the_filter_switches_the_list",
    ),
    "DL09": (
        "tests/unit/gui/quick/test_download_history.py::test_open_folder_success_says_nothing",
        "tests/unit/gui/quick/test_download_history.py::test_open_folder_failure_toasts",
    ),
    "DL10": (
        "tests/unit/gui/quick/test_downloads_vm.py::test_status_line",
        "tests/qml/test_downloads_page.py::test_layout_follows_the_prototype",
    ),
    "DL11": (
        "tests/unit/gui/quick/test_admission.py::test_admission_says_what_really_happened",
        "tests/unit/gui/quick/test_admission.py::test_correlated_check_complete_does_not_toast_manual_results",
    ),
    "DL12": (
        "tests/qml/test_downloads_page.py::test_layout_follows_the_prototype",
        "tests/qml/test_downloads_history.py::test_layout_follows_the_prototype",
    ),
    "SO01": (
        "tests/unit/gui/quick/test_sources_vm.py::test_active_rows_are_the_library_sources_by_domain",
        "tests/unit/gui/quick/test_sources_vm.py::test_exclude_writes_the_list_and_changes_the_count_line",
    ),
    "SO02": (
        "tests/unit/gui/quick/test_sources_vm.py::test_active_rows_are_the_library_sources_by_domain",
        "tests/unit/gui/quick/test_sources_vm.py::test_health_words_tones_and_latency",
        "tests/qml/test_sources_page.py::test_rows_show_their_health",
    ),
    "SO03": (
        "tests/unit/gui/quick/test_sources_vm.py::test_recheck_all_probes_the_active_sources_once",
        "tests/qml/test_sources_page.py::test_recheck_all_disables_itself_while_running",
    ),
    "SO04": (
        "tests/qml/test_sources_grid.py::test_the_language_menu_filters_and_focus_returns",
        "tests/qml/test_sources_grid.py::test_typing_in_the_filter_narrows_the_grid",
    ),
    "SO05": (
        "tests/qml/test_sources_grid.py::test_a_click_on_a_switch_changes_it_and_the_count_line",
        "tests/unit/gui/quick/test_source_list.py::test_set_excluded_adds_and_removes_sorted",
        "tests/unit/gui/quick/test_search_vm.py::test_a_search_asks_the_enabled_sources",
    ),
    "SO06": (
        "tests/qml/test_scraper_updates.py::test_check_then_update_then_what_changed",
        "tests/qml/test_scraper_updates.py::test_the_summary_dialog_follows_the_prototype",
    ),
    "SO07": "dropped: the adult-content sentence is left out; the adult sources link stays",
    "NT01": (
        "tests/unit/gui/quick/test_notifications_vm.py::test_filters_use_the_store_buckets",
        "tests/qml/test_notifications_page.py::test_the_filter_changes_the_rows",
        "tests/unit/gui/quick/test_notification_rows.py::test_rows_are_grouped_by_real_days",
    ),
    "NT02": (
        "tests/unit/gui/quick/test_notifications_vm.py::test_mark_all_read_flushes_clears_the_tint_and_announces",
        "tests/unit/gui/quick/test_notifications_vm.py::test_clear_all_asks_first",
    ),
    "NT03": (
        "tests/qml/test_error_details_dialog.py::test_the_dialog_shows_notice_summary_text_and_hint",
        "tests/qml/test_error_details_dialog.py::test_copy_changes_its_label",
        "tests/qml/test_notifications_page.py::test_details_opens_the_dialog",
    ),
    "NT04": (
        "tests/qml/test_shell_status.py::test_bell_dot_only_with_unread",
        "tests/unit/gui/quick/test_shell_vm.py::test_unread_and_bell_label_follow_notifications",
    ),
    "ST01": (
        "tests/unit/gui/quick/test_settings_vm.py::test_tabs_list_only_built_tabs_in_order",
        "tests/unit/gui/quick/test_settings_vm.py::test_the_footer_belongs_to_tabs_with_fields",
    ),
    "ST02": (
        "tests/unit/gui/quick/test_settings_vm.py::test_save_writes_runs_the_effects_of_changed_keys_only_and_toasts",
        "tests/unit/gui/quick/test_settings_vm.py::test_discard_returns_to_the_saved_values_and_toasts",
        "tests/unit/gui/quick/test_settings_vm.py::test_an_unrelated_save_keeps_a_value_saved_elsewhere",
        "tests/unit/gui/quick/test_settings_vm.py::test_an_edit_wins_over_a_value_saved_elsewhere_and_discard_shows_that_value",
        "tests/unit/gui/quick/test_settings_vm.py::test_saving_some_keys_never_writes_back_an_older_value",
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_the_readers_defaults_survive_an_unrelated_settings_save",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_the_first_run_folder_survives_an_unrelated_save",
    ),
    "ST03": (
        "tests/unit/gui/quick/test_settings_fields.py::test_reset_replaces_the_sections_and_keeps_the_blocked_groups",
        "tests/unit/gui/quick/test_settings_fields.py::test_reset_reports_cleared_probe_hosts",
    ),
    "ST04": (
        "tests/qml/test_settings_general.py::test_a_theme_card_switches_the_theme_at_once_and_marks_itself",
        "tests/qml/test_settings_general.py::test_the_theme_is_not_part_of_the_draft",
    ),
    "ST05": (
        "tests/unit/gui/quick/test_settings_general_vm.py::test_browse_drafts_the_chosen_folder",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_a_cancelled_browse_changes_nothing",
    ),
    "ST06": (
        "tests/unit/gui/quick/test_settings_general_vm.py::test_format_choice_groups_the_image_types",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_the_preview_follows_template_and_format",
    ),
    "ST07": (
        "tests/unit/gui/quick/test_settings_general_vm.py::test_format_choice_groups_the_image_types",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_choosing_images_takes_the_last_image_type",
    ),
    "ST08": (
        "tests/unit/gui/quick/test_settings_general_vm.py::test_save_pushes_concurrency_to_the_worker_only_when_it_changed",
        "tests/qml/test_settings_general.py::test_the_slider_shows_its_value_and_takes_arrow_keys",
    ),
    "ST09": (
        "tests/unit/gui/quick/test_settings_general.py::test_preview_of_a_template_that_cannot_be_formatted_shows_it_raw",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_the_preview_follows_template_and_format",
    ),
    "ST10": (
        "tests/unit/gui/quick/test_settings_kindle.py::test_the_scope_is_written_only_for_email_delivery",
        "tests/unit/gui/quick/test_settings_kindle.py::test_an_empty_server_is_refused_only_for_email_delivery",
    ),
    "ST11": (
        "tests/unit/gui/quick/test_settings_kindle_vm.py::test_send_test_needs_the_kindle_address_and_asks_for_focus",
        "tests/unit/gui/quick/test_settings_kindle.py::test_an_empty_password_keeps_the_stored_one",
    ),
    "ST12": (
        "tests/unit/gui/quick/test_settings_kindle.py::test_port_timeout_and_size_ranges_refuse_the_save",
        "tests/unit/gui/quick/test_settings_kindle.py::test_an_empty_server_is_refused_only_for_email_delivery",
    ),
    "ST13": (
        "tests/unit/gui/quick/test_settings_kindle_vm.py::test_check_login_uses_the_typed_values_and_reports",
        "tests/unit/gui/quick/test_settings_kindle_vm.py::test_send_test_needs_the_kindle_address_and_asks_for_focus",
    ),
    "ST14": (
        "tests/unit/gui/quick/test_settings_reader.py::test_defaults_show_what_applies_today",
        "tests/unit/gui/quick/test_settings_reader.py::test_saving_writes_the_keys_use_as_default_writes",
    ),
    "ST15": (
        "tests/unit/gui/quick/test_settings_reader.py::test_click_zones_prefetch_and_remove_write_their_keys",
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_reader_background_is_drafted_and_stored_outside_the_config",
    ),
    "ST16": (
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_the_reader_follows_always_dark",
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_reader_background_is_drafted_and_stored_outside_the_config",
    ),
    "ST17": (
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_read_online_saves_and_publishes_the_event_only_when_it_changed",
        "tests/unit/gui/quick/test_chapters_vm.py::test_without_online_reading_a_chapter_is_downloaded_not_opened",
    ),
    "ST18": (
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_on_the_packaged_build_nothing_is_installed_and_the_daily_check_is_rescheduled",
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_saving_enabled_installs_the_schedule_with_the_time_and_folders",
    ),
    "ST19": (
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_the_network_switch_is_applied_after_the_save",
        "tests/unit/gui/quick/test_settings_advanced.py::test_network_hint",
    ),
    "ST20": (
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_on_the_packaged_build_nothing_is_installed_and_the_daily_check_is_rescheduled",
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_check_now_calls_the_shell_and_the_label_follows",
    ),
    "ST21": (
        "tests/unit/gui/quick/test_settings_advanced.py::test_threshold_range",
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_partial_and_command_keys_are_written",
    ),
    "ST22": (
        "tests/unit/gui/quick/test_settings_advanced.py::test_an_empty_command_refuses_the_save_only_while_enabled",
        "tests/unit/gui/quick/test_settings_advanced_vm.py::test_partial_and_command_keys_are_written",
    ),
    "ST23": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_import_merge_reads_writes_reloads_and_toasts",
        "tests/unit/gui/quick/test_settings_data_vm.py::test_export_asks_for_a_file_and_toasts_the_count",
    ),
    "ST24": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_the_cache_value_counts_covers_and_online_pages",
        "tests/unit/gui/quick/test_settings_data_vm.py::test_clear_cache_asks_clears_both_and_measures_again",
    ),
    "ST25": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_install_opens_the_installer",
        "tests/qml/test_settings_data.py::test_install_opens_the_dialog",
    ),
    "ST26": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_open_logs_toasts_either_way",
    ),
    "ST27": (
        "tests/unit/gui/quick/test_settings_about_vm.py::test_version_text_and_license",
        "tests/unit/gui/quick/test_settings_about_vm.py::test_copy_after_the_checks_copies_the_formatted_text_and_says_copied_for_a_while",
    ),
    "ST28": (
        "tests/qml/test_settings_about.py::test_the_scraper_row_is_the_same_as_in_advanced",
        "tests/qml/test_settings_about.py::test_show_details_lists_the_rows_and_hide_removes_them",
    ),
    "ST29": (
        "tests/qml/test_tracker_sync_dialog.py::test_the_sync_now_row_needs_a_connected_tracker",
        "tests/unit/gui/quick/test_tracker_sync.py::test_sync_now_reads_every_connected_tracker",
    ),
    "ST30": (
        "tests/qml/test_settings_frame.py::test_a_child_row_is_indented_and_follows_its_parent",
        "tests/qml/test_settings_frame.py::test_the_frame_follows_the_prototype",
    ),
    "ST31": (
        "tests/qml/test_settings_frame.py::test_fields_carry_their_labels_as_accessible_names",
        "tests/qml/test_settings_frame.py::test_typing_in_a_field_makes_the_footer_dirty_and_discard_puts_the_text_back",
    ),
    "TR01": (
        "tests/unit/gui/quick/test_tracker_requests.py::test_the_controller_routes_the_request_event",
        "tests/unit/gui/quick/test_tracker_requests.py::test_results_reach_the_receiver_in_order",
        "tests/unit/gui/test_tracker_service.py::test_jobs_never_overlap",
    ),
    "TR02": (
        "tests/unit/gui/quick/test_trackers_vm.py::test_connect_opens_one_tracker_dialog",
        "tests/unit/gui/quick/test_trackers_vm.py::test_another_sign_in_in_progress_is_a_toast",
    ),
    "TR03": (
        "tests/unit/gui/quick/test_trackers_vm.py::test_disconnect_asks_first",
        "tests/qml/test_tracker_dialog.py::test_the_disconnect_step",
        "tests/unit/gui/quick/test_tracker_connect.py::test_disconnect_with_links_offers_to_remove_them",
    ),
    "TR04": (
        "tests/unit/gui/quick/test_tracker_sync.py::test_sync_now_reads_every_connected_tracker",
        "tests/unit/gui/quick/test_tracker_sync.py::test_the_results",
    ),
    "TR05": (
        "tests/unit/gui/quick/test_settings_data_vm.py::test_import_waits_for_a_running_tracker_sync",
        "tests/unit/gui/quick/test_settings_data_vm.py::test_cancel_ends_the_wait_and_resumes_the_trackers",
        "tests/qml/test_settings_data.py::test_a_running_backup_shows_its_status_in_place_of_the_buttons",
    ),
    "TR06": (
        "tests/unit/gui/quick/test_tracker_links.py::test_not_linked_rows",
        "tests/unit/gui/quick/test_tracker_links.py::test_linked_rows",
    ),
    "TR07": (
        "tests/unit/gui/quick/test_tracker_import.py::test_open_reads_both_lists_when_both_are_connected",
        "tests/unit/gui/quick/test_tracker_import.py::test_another_list_without_edits_is_read_at_once",
    ),
    "TR08": (
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_strip_panel_values",
        "tests/unit/gui/quick/reader/test_session.py::test_trackers_get_a_newly_read_chapter_only",
    ),
    "TR09": (
        "tests/unit/gui/quick/test_tracker_connect.py::test_pasted_text_is_kept_nowhere",
        "tests/unit/gui/quick/test_tracker_connect.py::test_without_a_client_id_a_connect_starts_on_setup",
    ),
    "RD01": (
        "tests/unit/gui/quick/reader/test_artifact.py::test_a_title_that_needs_sanitising_uses_the_sanitised_folder",
        "tests/unit/gui/quick/reader/test_artifact.py::test_an_invalid_chapter_label_folder_is_ignored",
        "tests/qml/test_reader_open.py::test_the_opened_chapter_shows_its_pages",
    ),
    "RD02": (
        "tests/unit/gui/quick/reader/test_artifact.py::test_the_suffixes_go_pdf_epub_cbz_zip",
        "tests/unit/gui/quick/reader/test_artifact.py::test_the_chapter_image_folder_is_a_folder",
        "tests/qml/test_reader_open.py::test_the_opened_chapter_shows_its_pages",
    ),
    "RD03": (
        "tests/unit/gui/quick/reader/test_session.py::test_a_slow_chapter_says_so_and_opens_when_indexed",
        "tests/unit/gui/quick/test_reader_vm.py::test_texts_per_state",
    ),
    "RD04": (
        "tests/qml/test_reader_open.py::test_a_missing_chapter_says_so_centred",
        "tests/unit/gui/quick/reader/test_unreadable.py::test_nothing_readable_stays_empty_and_other_cases_are_kept",
    ),
    "RD05": (
        "tests/unit/gui/quick/reader/test_window.py::test_open_decodes_only_the_window_visible_first",
        "tests/unit/gui/quick/reader/test_window.py::test_previews_are_released_outside_the_reading_window",
        "tests/qml/test_reader_strip.py::test_the_strip_is_shown_and_pages_are_looked_up_on_the_interface_thread",
    ),
    "RD06": (
        "tests/unit/gui/quick/reader/test_window.py::test_ratio_change_rerasters_and_keeps_pixels",
        "tests/qml/test_reader_strip.py::test_a_page_shows_its_stand_in_until_its_pixels_arrive",
    ),
    "RD07": (
        "tests/unit/gui/quick/reader/test_window.py::test_older_raster_previews_an_empty_page_only",
        "tests/unit/gui/quick/reader/test_window.py::test_hidpi_raster_is_one_pixel_per_device_pixel",
        "tests/qml/test_reader_strip.py::test_pixels_reach_the_screen",
    ),
    "RD08": (
        "tests/unit/gui/quick/test_reader_vm.py::test_r_retries_the_failed_pages_on_screen",
        "tests/qml/test_reader_strip.py::test_a_failed_page_says_so_and_retries",
        "tests/unit/gui/quick/reader/test_window.py::test_retry_visible_retries_only_failed_pages_on_screen",
    ),
    "RD09": (
        "tests/qml/test_reader_strip.py::test_a_tall_page_is_sharp_over_its_whole_height",
        "tests/unit/gui/quick/reader/test_window.py::test_a_tall_raster_is_three_tiles",
    ),
    "RD10": (
        "tests/unit/gui/quick/reader/test_strip.py::test_column_per_preset",
        "tests/unit/gui/quick/reader/test_strip.py::test_a_viewport_too_small_gets_the_medium_column",
        "tests/qml/test_reader_strip.py::test_geometry",
    ),
    "RD11": (
        "tests/unit/gui/quick/reader/test_paged.py::test_single_page_fits_the_window_without_scrolling",
        "tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard",
    ),
    "RD12": (
        "tests/qml/test_reader_paged.py::test_a_wide_page_is_alone_in_double",
        "tests/unit/gui/quick/reader/test_paged.py::test_rtl_pair_puts_the_lower_page_on_the_right",
        "tests/qml/test_reader_view_menu.py::test_first_page_alone_shows_and_changes_the_pairing",
    ),
    "RD13": (
        "tests/unit/gui/quick/reader/test_paged.py::test_the_fits",
        "tests/unit/gui/quick/test_reader_vm.py::test_fit_keys_change_and_remember_the_fit",
        "tests/qml/test_reader_input.py::test_the_fit_rows_show_their_keys",
    ),
    "RD14": (
        "tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard",
        "tests/unit/gui/quick/reader/test_window.py::test_layout_switch_keeps_the_page",
        "tests/unit/gui/quick/test_reader_vm.py::test_set_layout_switches_stores_and_announces_once",
    ),
    "RD15": (
        "tests/unit/gui/quick/reader/test_options.py::test_each_option_follows_series_global_then_built_in",
        "tests/unit/gui/quick/reader/test_options.py::test_use_as_default_writes_the_six_globals_in_one_save",
        "tests/unit/gui/quick/test_reader_vm.py::test_set_option_stores_applies_and_announces_once",
    ),
    "RD16": (
        "tests/qml/test_reader_view_menu.py::test_the_sections_follow_the_layout_and_the_menu_sits_below_view",
        "tests/qml/test_reader_view_menu.py::test_reset_is_enabled_only_with_a_series_value",
        "tests/unit/gui/quick/test_reader_vm.py::test_reset_series_follows_the_defaults_again",
    ),
    "RD17": (
        "tests/unit/gui/quick/test_reader_vm.py::test_paged_open_and_direction_change_show_the_notice",
        "tests/qml/test_reader_view_menu.py::test_the_notice",
        "tests/unit/gui/quick/reader/test_notice.py::test_a_notice_shows_for_its_time_and_is_replaced",
    ),
    "RD18": (
        "tests/qml/test_reader_zoom.py::test_the_zoom_group_and_its_buttons",
        "tests/qml/test_reader_zoom.py::test_the_zoom_keys_on_the_page_and_on_a_bar_control",
        "tests/unit/gui/quick/test_reader_vm.py::test_the_zoom_values_follow_the_steps",
        "tests/unit/gui/quick/reader/test_zoom.py::test_can_step",
    ),
    "RD19": (
        "tests/unit/gui/quick/test_reader_vm.py::test_the_zoom_keys",
        "tests/qml/test_reader_zoom.py::test_the_zoom_keys_on_the_page_and_on_a_bar_control",
    ),
    "RD20": (
        "tests/qml/test_reader_zoom.py::test_ctrl_wheel_zooms_at_the_pointer",
        "tests/unit/gui/quick/reader/test_input.py::test_ctrl_wheel_counts_whole_notches",
        "tests/unit/gui/quick/test_reader_vm.py::test_ctrl_wheel_zooms_at_the_pointer",
    ),
    "RD21": (
        "tests/unit/gui/quick/test_reader_vm.py::test_a_pinch_zooms_to_the_nearest_rung",
        "tests/unit/gui/quick/reader/test_input.py::test_pinch_takes_the_nearest_rung_of_its_start",
    ),
    "RD22": (
        "tests/unit/gui/quick/reader/test_window_zoom.py::test_wheel_zoom_keeps_the_strip_point_under_the_cursor",
        "tests/unit/gui/quick/reader/test_window_zoom.py::test_keyboard_zoom_keeps_the_horizontal_centre_of_a_wide_strip",
        "tests/qml/test_reader_zoom.py::test_ctrl_wheel_zooms_at_the_pointer",
    ),
    "RD23": (
        "tests/qml/test_reader_zoom.py::test_a_left_drag_pans_past_the_threshold",
        "tests/qml/test_reader_input.py::test_a_drag_pans_and_never_turns",
        "tests/unit/gui/quick/test_reader_vm.py::test_a_drag_pans_from_where_it_began",
    ),
    "RD24": (
        "tests/unit/gui/quick/reader/test_paged.py::test_the_centre_a_relayout_keeps",
        "tests/unit/gui/quick/reader/test_window.py::test_resize_refits_once_after_the_debounce",
        "tests/qml/test_reader_paged.py::test_a_resize_centres_the_page_again",
        "tests/qml/test_reader_strip.py::test_a_resize_keeps_the_page_at_the_top",
    ),
    "RD25": (
        "tests/unit/gui/quick/reader/test_turning.py::test_space_scrolls_the_page_then_turns",
        "tests/unit/gui/quick/test_reader_vm.py::test_reading_keys_turn_right_to_left",
        "tests/qml/test_reader_paged.py::test_the_layout_buttons_switch_and_turn_by_keyboard",
    ),
    "RD26": (
        "tests/unit/gui/quick/test_reader_vm.py::test_reading_keys_scroll_the_strip_as_the_users_move",
        "tests/qml/test_reader_input.py::test_up_down_on_a_layout_button_scroll_the_strip",
        "tests/unit/gui/quick/reader/test_turning.py::test_page_keys_move_most_of_a_screen_and_arrows_stay",
    ),
    "RD27": (
        "tests/unit/gui/quick/test_reader_vm.py::test_escape_goes_back",
        "tests/qml/test_reader_fullscreen.py::test_the_menu_takes_esc_first",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_esc_leaves_fullscreen_before_the_reader",
        "tests/qml/test_reader_bottom_bar.py::test_empty_input_and_esc_change_nothing",
    ),
    "RD28": (
        "tests/unit/gui/quick/reader/test_turning.py::test_held_keys_stop_at_the_first_and_last_view",
        "tests/unit/gui/quick/reader/test_input.py::test_held_keys_read_and_letters_wait",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_held_keys_and_ctrl_f_do_nothing",
    ),
    "RD29": (
        "tests/unit/gui/quick/reader/test_input.py::test_wheel_stops_at_the_page_edge_and_turns_after_a_pause",
        "tests/unit/gui/quick/reader/test_input.py::test_wheel_turns_once_per_notch_and_once_per_fine_gesture",
        "tests/unit/gui/quick/test_reader_vm.py::test_the_paged_wheel_turns_at_the_edge",
        "tests/qml/test_reader_input.py::test_a_wheel_notch_turns_a_fitting_page_and_the_cursor",
    ),
    "RD30": (
        "tests/qml/test_reader_zoom.py::test_a_plain_wheel_scrolls_the_strip_at_once",
        "tests/unit/gui/quick/test_reader_vm.py::test_a_plain_wheel_scrolls_as_the_users_move",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_a_forward_key_and_wheel_mark_with_the_end_on_screen",
    ),
    "RD31": (
        "tests/qml/test_reader_input.py::test_a_click_on_a_side_third_turns",
        "tests/qml/test_reader_input.py::test_two_fast_clicks_turn_two_views",
        "tests/unit/gui/quick/test_reader_vm.py::test_zones_follow_the_visual_direction",
        "tests/unit/gui/quick/test_reader_vm.py::test_click_zones_off_and_continuous_never_turn",
    ),
    "RD32": (
        "tests/unit/gui/quick/test_reader_vm.py::test_mouse_back_and_forward_turn",
        "tests/qml/test_reader_input.py::test_the_back_and_forward_buttons_turn_one_view",
        "tests/unit/gui/quick/reader/test_input.py::test_horizontal_wheel_never_turns",
    ),
    "RD33": (
        "tests/unit/gui/quick/reader/test_turning.py::test_end_panel_then_a_calm_second_press_crosses",
        "tests/unit/gui/quick/reader/test_turning.py::test_pointer_turns_show_the_panel_and_never_cross",
        "tests/qml/test_reader_chapters.py::test_the_end_panel_replaces_the_last_view",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_arming_shows_the_notice_and_a_calm_press_crosses",
    ),
    "RD34": (
        "tests/unit/gui/quick/reader/test_turning.py::test_press_again_at_the_bottom_crosses",
        "tests/qml/test_reader_chapters.py::test_the_strip_panel_sits_under_the_last_page",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_strip_panel_values",
    ),
    "RD35": (
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_n_without_a_next_chapter_says_so",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_a_download_for_the_series_shows_the_next_chapter",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_no_neighbours_no_hints",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_any_check_can_list_a_next_chapter_read_online",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_the_network_and_the_online_switch_find_the_neighbours_again",
    ),
    "RD36": (
        "tests/qml/test_reader_chapters.py::test_panel_buttons_take_tab_focus_and_activate_with_return",
        "tests/qml/test_reader_chapters.py::test_tab_onto_the_strip_panel_shows_it_without_reading",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_panel_height_sets_the_tail_and_reveal_moves",
    ),
    "RD37": (
        "tests/unit/gui/quick/reader/test_session.py::test_mark_read_once",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_paged_arrival_on_the_last_view_marks",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once",
    ),
    "RD38": (
        "tests/unit/gui/quick/reader/test_session.py::test_trackers_get_a_newly_read_chapter_only",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_the_user_scrolling_to_the_end_marks_once",
    ),
    "RD39": (
        "tests/unit/gui/quick/reader/test_session.py::test_marking_read_notes_the_removal_only_with_the_setting_on",
        "tests/unit/gui/quick/reader/test_removal.py::test_leaving_removes_at_the_first_idle_tick",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_remove_after_read_through_the_panel",
        "tests/unit/gui/quick/test_reader_vm.py::test_close_removes_before_the_final_state_flush",
    ),
    "RD40": (
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_prev_and_next_follow_the_downloads",
        "tests/qml/test_reader_chapters.py::test_prev_and_next_sit_before_the_layouts",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_n_and_p_open_the_neighbours",
    ),
    "RD41": (
        "tests/unit/gui/quick/reader/test_prefetch.py::test_manual_mode_prefetches_immediate_next",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_opening_a_chapter_prefetches_after_the_first_layout",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_no_prefetch_is_deferred_with_the_setting_off",
        "tests/unit/gui/quick/reader/test_prefetch.py::test_a_late_check_asks_for_the_next_of_the_chapter_read_now",
        "tests/unit/gui/quick/reader/test_prefetch.py::test_a_late_check_of_another_series_gives_the_held_chapter_its_own",
        "tests/unit/gui/quick/test_reader_chapters_vm.py::test_a_check_completion_names_the_chapter_on_screen",
    ),
    "RD42": (
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_drag_previews_only_then_jumps_once_on_release",
        "tests/qml/test_reader_bottom_bar.py::test_held_click_previews_then_a_drag_ends_in_one_jump",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_right_to_left_mirrors_the_slider",
    ),
    "RD43": (
        "tests/qml/test_reader_bottom_bar.py::test_keys_on_the_slider_read_and_the_wheel_is_ignored",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_paged_views_and_panels",
    ),
    "RD44": (
        "tests/unit/gui/quick/reader/test_seek.py::test_strip_progress_and_the_read_rule",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_the_page_name_follows_the_place",
        "tests/qml/test_reader_bottom_bar.py::test_the_bar_boxes",
    ),
    "RD45": (
        "tests/qml/test_reader_bottom_bar.py::test_g_opens_the_field_and_enter_jumps",
        "tests/qml/test_reader_bottom_bar.py::test_a_click_on_the_field_gives_the_focus_back",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_go_to_page_clamps",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_g_asks_for_the_page_entry_only_with_pages",
    ),
    "RD46": (
        "tests/unit/gui/quick/reader/test_session.py::test_the_autosave_starts_once_and_saves",
        "tests/unit/gui/quick/test_reader_vm.py::test_only_the_users_moves_start_the_autosave",
    ),
    "RD47": (
        "tests/unit/gui/quick/reader/test_position.py::test_position_saves_and_restores_as_an_anchor",
        "tests/qml/test_reader_strip.py::test_a_chapter_reopens_where_it_was_left",
        "tests/qml/test_reader_paged.py::test_a_paged_chapter_reopens_at_its_saved_view",
    ),
    "RD48": (
        "tests/qml/test_reader_open.py::test_top_bar_metrics",
        "tests/qml/test_reader_open.py::test_a_long_title_elides_and_the_chapter_stays_whole",
        "tests/qml/test_reader_open.py::test_back_by_click_and_by_escape",
        "tests/unit/gui/quick/test_reader_vm.py::test_texts_per_state",
    ),
    "RD49": (
        "tests/qml/test_reader_input.py::test_arrows_on_a_layout_button_read_and_change_nothing",
        "tests/qml/test_reader_strip.py::test_reading_keys_on_a_retry_button_read",
        "tests/unit/gui/quick/reader/test_input.py::test_held_keys_read_and_letters_wait",
    ),
    "RD50": (
        "tests/unit/gui/quick/reader/test_credit.py::test_mangadex_and_its_groups",
        "tests/qml/test_reader_open.py::test_the_credit_strip",
    ),
    "RD51": (
        "tests/qml/test_reader_online.py::test_the_online_strip",
        "tests/unit/gui/quick/reader/test_online.py::test_a_chapter_without_a_copy_opens_online",
        "tests/unit/gui/quick/reader/test_online.py::test_the_first_page_opens_the_chapter",
        "tests/qml/test_reader_online.py::test_the_first_page_shows_while_the_others_arrive",
        "tests/unit/gui/quick/reader/test_online.py::test_no_prefetch_for_a_chapter_read_online",
    ),
    "RD52": (
        "tests/qml/test_reader_fullscreen.py::test_the_button_enters_and_shows_its_state",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_f_enters_and_leaves_a_normal_window",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_f11_and_the_button_do_the_same",
    ),
    "RD53": (
        "tests/qml/test_reader_fullscreen.py::test_bars_float_at_the_edges",
        "tests/qml/test_reader_fullscreen.py::test_a_bar_over_the_focused_control_is_withheld",
        "tests/unit/gui/quick/reader/test_fullscreen.py::test_bars_start_hidden_and_pinned_bars_start_shown",
    ),
    "RD54": (
        "tests/unit/gui/quick/reader/test_fullscreen.py::test_hides_after_a_rest_and_returns_on_a_move",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_a_press_and_a_drag_show_the_cursor",
        "tests/qml/test_reader_fullscreen.py::test_the_cursor_hides_on_the_page",
    ),
    "RD55": (
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_esc_leaves_fullscreen_before_the_reader",
        "tests/unit/gui/quick/test_reader_fullscreen_vm.py::test_every_way_out_restores_the_window",
        "tests/qml/test_reader_fullscreen.py::test_the_real_window_goes_fullscreen_and_back",
    ),
    "RD56": (
        "tests/unit/gui/quick/test_settings_reader_vm.py::test_the_reader_follows_always_dark",
        "tests/qml/test_reader_open.py::test_always_dark_gives_the_reader_the_dark_palette_in_the_light_theme",
    ),
    "RD57": (
        "tests/qml/test_reader_strip.py::test_the_place_is_saved_on_leaving_and_cleared_at_the_top",
        "tests/unit/gui/quick/test_reader_vm.py::test_deactivation_saves_before_the_window_closes",
        "tests/unit/gui/quick/test_reader_vm.py::test_leaving_forgets_the_strip",
    ),
    "RD58": (
        "tests/unit/gui/quick/test_close_flow.py::test_the_reading_position_is_saved_between_the_two_saves_once",
        "tests/unit/gui/quick/test_reader_vm.py::test_close_saves_before_the_window_shuts_down",
    ),
    "RD59": (
        "tests/qml/test_reader_open.py::test_focus_and_tab_order",
        "tests/unit/gui/quick/test_reader_seek_vm.py::test_the_page_name_follows_the_place",
        "tests/unit/gui/quick/test_reader_vm.py::test_texts_per_state",
    ),
    "RD60": (
        "tests/unit/gui/quick/test_reader_window_model.py::test_moving_down_by_one_removes_at_the_front_and_inserts_at_the_back",
        "tests/unit/gui/quick/reader/test_session.py::test_leaving_another_open_and_shutdown_save_the_chapter_left",
    ),
    "KB01": (
        "tests/qml/test_icons.py::test_icon_button_click_space_return_enter",
        "tests/qml/test_buttons.py::test_pill_click_space_return",
        "tests/qml/test_library_tools.py::test_list_row_space_and_menu_key",
    ),
    "KB02": (
        "tests/qml/test_buttons.py::test_focus_ring_shows_for_tab_focus_only",
        "tests/qml/test_buttons.py::test_focus_ring_does_not_change_the_control_size",
    ),
    "KB03": (
        "tests/qml/test_page_scroller.py::test_scroller_is_not_a_tab_stop",
        "tests/qml/test_page_scroller.py::test_tab_focus_scrolls_the_control_into_view",
        "tests/qml/test_shell_status.py::test_the_tab_walk_closes_through_the_title_bar",
    ),
    "KB04": (
        "tests/qml/test_library_shelf.py::test_ctrl_f_focuses_the_filter",
        "tests/qml/test_search_page.py::test_ctrl_f_focuses_the_field",
        "tests/qml/test_sources_grid.py::test_ctrl_f_focuses_the_filter",
    ),
    "KB05": (
        "tests/qml/test_detail_page.py::test_back_link_and_shortcut",
        "tests/qml/test_navigation.py::test_back_link_on_detail_returns_to_the_library",
    ),
    "KB06": (
        "tests/qml/test_dialog_host.py::test_tab_stays_inside_the_dialog",
        "tests/qml/test_dialog_host.py::test_escape_rejects",
        "tests/qml/test_dialog_host.py::test_cancel_is_focused_by_default_and_confirm_when_asked",
        "tests/qml/test_dialog_host.py::test_the_tab_walk_stays_in_the_confirm",
    ),
    "A11Y01": (
        "tests/qml/test_title_bar.py::test_names_for_assistive_tech",
        "tests/qml/test_shell_status.py::test_downloads_badge_and_its_name",
        "tests/qml/test_shell_status.py::test_indicator_click_and_return_and_names",
    ),
    "A11Y02": (
        "tests/qml/test_library_shelf.py::test_accessible_names",
        "tests/unit/gui/quick/test_chapter_rows.py::test_accessible_names",
        "tests/qml/test_buttons.py::test_buttons_are_named_for_assistive_tech",
    ),
    "A11Y03": (
        "tests/qml/test_remove_dialog.py::test_a_long_title_wraps_in_the_heading",
        "tests/qml/test_sources_grid.py::test_a_tile_is_named_by_its_domain",
        "tests/qml/test_downloads_page.py::test_a_row_and_its_button_are_named",
    ),
    "A11Y04": (
        "tests/qml/test_settings_frame.py::test_fields_carry_their_labels_as_accessible_names",
        "tests/unit/gui/quick/test_settings_vm.py::test_changing_a_refused_field_clears_its_reason",
    ),
    "A11Y05": (
        "tests/qml/test_toast_host.py::test_each_toast_is_announced_once",
        "tests/qml/test_toast_host.py::test_toast_shows_text_bottom_centre",
    ),
    "TH01": (
        "tests/unit/gui/quick/test_appearance.py::test_set_theme_stores_and_signals_once",
        "tests/qml/test_theme_tokens.py::test_palette_follows_the_theme",
        "tests/qml/test_theme_tokens.py::test_theme_choice_is_stored",
    ),
    "TH02": (
        "tests/unit/gui/quick/test_strings.py::test_status_order_and_labels_match_the_current_interface",
        "tests/unit/gui/quick/test_strings.py::test_status_tones",
    ),
    "TH03": (
        "tests/unit/gui/quick/test_icon_render.py::test_icon_files_match_the_name_list",
        "tests/qml/test_icons.py::test_icon_follows_the_theme",
    ),
    "MO01": (
        "tests/unit/gui/quick/test_detail_cards.py::test_backup_line",
        "tests/qml/test_detail_cards.py::test_sources_card",
    ),
    "MO02": (
        "tests/unit/gui/quick/test_edit_series_vm.py::test_the_draft_swap_swaps_fields_only",
        "tests/unit/gui/quick/test_edit_series_vm.py::test_swap_needs_the_backup_on_and_both_addresses",
    ),
    "MO03": (
        "tests/qml/test_download_range.py::test_the_check_box_skips_chapters_on_this_device",
    ),
    "MO04": (
        "tests/unit/gui/quick/test_tracker_links.py::test_the_card_says_when_it_was_synced",
    ),
    "MO05": (
        "tests/unit/gui/quick/test_sources_vm.py::test_checked_text_uses_the_later_time",
        "tests/qml/test_sources_page.py::test_rows_show_their_health",
    ),
    "MO06": (
        "tests/qml/test_downloads_history.py::test_the_kindle_tag_shows_only_for_sent_chapters",
        "tests/unit/gui/quick/test_download_history.py::test_history_shows_kindle_and_deletion_status",
    ),
    "MO07": (
        "tests/unit/gui/quick/test_settings_general.py::test_preview_uses_the_sample_and_the_format",
        "tests/unit/gui/quick/test_settings_general_vm.py::test_the_preview_follows_template_and_format",
    ),
    "MO08": (
        "tests/qml/test_settings_general.py::test_a_theme_card_switches_the_theme_at_once_and_marks_itself",
    ),
}

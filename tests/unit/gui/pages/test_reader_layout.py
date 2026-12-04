"""
Reader layout model: spread grouping, fit, the continuous strip, the
reading position anchor and the read rule. Pure geometry, no display.
"""

import ast
from pathlib import Path

import pytest

from memanga.gui.pages import reader_layout as rl

PORTRAIT = (1000, 1500)
WIDE = (2000, 1500)


# ── Views (spreads) ──────────────────────────────────────────────────────


class TestBuildViews:
    def test_cover_alone_then_pairs(self):
        sizes = [PORTRAIT] * 8
        assert rl.build_views(sizes, "double", cover_alone=True) == [
            (0, 0), (1, 2), (3, 4), (5, 6), (7, 7)]
        assert rl.build_views(sizes, "double", cover_alone=False) == [
            (0, 1), (2, 3), (4, 5), (6, 7)]

    def test_wide_pages_are_alone_and_pairing_restarts_after_them(self):
        sizes = [PORTRAIT] * 8
        sizes[3] = WIDE
        assert rl.build_views(sizes, "double") == [
            (0, 0), (1, 2), (3, 3), (4, 5), (6, 7)]
        sizes[4] = WIDE
        views = rl.build_views(sizes, "double")
        assert (3, 3) in views and (4, 4) in views
        assert rl.build_views([PORTRAIT], "double") == [(0, 0)]
        assert rl.build_views([], "double") == []

    def test_unknown_sizes_pair_as_portrait_and_regroup_keeps_a_start(self):
        sizes = [None, (0, 0), None, PORTRAIT, None, None]
        assert rl.build_views(sizes, "double") == [
            (0, 0), (1, 2), (3, 4), (5, 5)]
        # Page 3 turns out to be wide: the grouping is rebuilt, and a
        # view on screen that starts at page 1 still starts there.
        sizes[3] = WIDE
        assert rl.build_views(sizes, "double", keep_start=1) == [
            (0, 0), (1, 2), (3, 3), (4, 5)]
        # A kept start that would sit inside a pair splits it.
        assert rl.build_views([PORTRAIT] * 6, "double", keep_start=2) == [
            (0, 0), (1, 1), (2, 3), (4, 5)]

    def test_other_layouts_show_one_page_per_view(self):
        assert rl.build_views([PORTRAIT, WIDE, None], "single") == [
            (0, 0), (1, 1), (2, 2)]
        assert rl.build_views([PORTRAIT] * 2, "continuous") == [
            (0, 0), (1, 1)]

    def test_view_lookup_and_stepping(self):
        views = [(0, 0), (1, 2), (3, 3), (4, 5)]
        assert [rl.view_index(views, p) for p in range(6)] == [
            0, 1, 1, 2, 3, 3]
        assert rl.view_index(views, 99) == 3
        assert rl.view_index(views, -4) == 0
        assert rl.step_view(views, 1, +1) == 2
        assert rl.step_view(views, 3, +1) == 3
        assert rl.step_view(views, 0, -1) == 0


# ── Fit ──────────────────────────────────────────────────────────────────


class TestFit:
    def test_fit_page_scales_and_caps_enlargement(self):
        viewport = (1600, 900)
        assert rl.fit_scale((1000, 1500), viewport, "page") == \
            pytest.approx(0.6)
        assert rl.fit_scale((400, 600), viewport, "page") == \
            pytest.approx(1.5)
        assert rl.fit_scale((200, 300), viewport, "page") == \
            pytest.approx(2.0)

    def test_other_fits_use_their_axis(self):
        viewport = (1600, 900)
        assert rl.fit_scale((1000, 1500), viewport, "original") == 1.0
        assert rl.fit_scale((5000, 9000), viewport, "original") == 1.0
        assert rl.fit_scale((1000, 1500), viewport, "width") == \
            pytest.approx(1.6)
        assert rl.fit_scale((1000, 1500), viewport, "height") == \
            pytest.approx(0.6)
        # Unknown fit values fall back to the default (page).
        assert rl.resolve_fit("bogus") == "page"
        assert rl.fit_scale((1000, 1500), viewport, "bogus") == \
            pytest.approx(0.6)

    @pytest.mark.parametrize("viewport", [(0, 0), (-5, 300), (800, -1)])
    def test_degenerate_viewport_gives_a_positive_scale(self, viewport):
        for fit in rl.FITS:
            assert rl.fit_scale((1000, 1500), viewport, fit) > 0
        assert all(w > 0 and h > 0 for w, h in
                   rl.view_sizes([(1000, 1500)], viewport, "page"))

    def test_fit_width_reserves_the_scrollbar_only_when_it_will_show(self):
        viewport, bar = (1600, 900), (15, 15)
        # Overflows the height at full width: fitted without the bar.
        assert rl.fitted_scale((1000, 3000), viewport, "width", bar) == \
            pytest.approx(1585 / 1000)
        # Fits the height at full width: the full width is used.
        assert rl.fitted_scale((1000, 500), viewport, "width", bar) == \
            pytest.approx(1.6)

    def test_fit_page_result_stays_inside_the_viewport(self):
        for size in [(1000, 1500), (2000, 1500), (333, 777), (1, 1)]:
            [(w, h)] = rl.view_sizes([size], (1577, 873), "page")
            assert w <= 1577 and h <= 873

    def test_pair_shares_one_height_with_no_gap(self):
        viewport = (1600, 900)
        left, right = rl.view_sizes([(1000, 1500), (800, 1400)], viewport,
                                    "page")
        assert left[1] == right[1]
        # Fitted as one unit: the pair fits the viewport together.
        assert left[0] + right[0] <= viewport[0]
        assert left[1] <= viewport[1]
        # Each page keeps its own proportions.
        assert left[0] / left[1] == pytest.approx(1000 / 1500, abs=0.01)
        assert right[0] / right[1] == pytest.approx(800 / 1400, abs=0.01)

    def test_zoom_multiplies_the_fitted_size(self):
        [base] = rl.view_sizes([(1000, 1500)], (1600, 900), "page")
        [zoomed] = rl.view_sizes([(1000, 1500)], (1600, 900), "page", 1.5)
        assert zoomed == (900, 1350) and base == (600, 900)

    def test_enlarging_never_makes_a_huge_raster(self):
        # A narrow, very tall strip fitted to width is not enlarged past
        # its natural size when that would exceed the pixel budget.
        [(w, h)] = rl.view_sizes([(800, 60000)], (1600, 900), "width")
        assert (w, h) == (800, 60000)

    def test_paged_viewport_padding_and_fallback(self):
        assert rl.paged_viewport((1624, 924)) == ((1600, 900), 12)
        assert rl.paged_viewport((100, 30)) == (
            (rl.FALLBACK_VIEWPORT[0] - 24, rl.FALLBACK_VIEWPORT[1] - 24), 12)


# ── Continuous strip ─────────────────────────────────────────────────────


class TestStrip:
    def test_column_rule(self):
        assert rl.strip_column_width(1000) == 960
        assert rl.strip_column_width(3000) == 1200
        assert rl.strip_column_width(200) == 800

    def test_prefetch_follows_the_direction_of_travel(self):
        order, keep = rl.prefetch_window(5, 5, 20, 3, 1, +1)
        assert order == [5, 6, 7, 8, 4]
        assert keep == (3, 9)
        order, keep = rl.prefetch_window(5, 5, 20, 3, 1, -1)
        assert order == [5, 4, 3, 2, 6]
        assert keep == (1, 7)
        # Clamped at both ends; a span of visible units comes first.
        assert rl.prefetch_window(0, 0, 20, 3, 1, -1)[0] == [0, 1]
        assert rl.prefetch_window(19, 19, 20, 3, 1, +1) == ([19, 18],
                                                            (17, 19))
        assert rl.prefetch_window(4, 6, 20, 3, 1, +1)[0] == [
            4, 5, 6, 7, 8, 9, 3]
        assert rl.prefetch_window(0, 0, 0, 3, 1) == ([], (0, -1))

    def test_page_end_is_where_the_last_page_meets_the_window_bottom(self):
        offsets, heights = [0, 600, 1300], [600, 700, 500]
        assert rl.page_end(offsets, heights, 800) == 1000
        assert rl.page_end(offsets, heights, 2000) == 0  # the pages fit
        assert rl.page_end([], [], 800) == 0

    def test_width_presets_cap_the_column(self):
        widths = rl.STRIP_WIDTHS
        assert widths == {"narrow": 720, "medium": 900, "wide": 1200,
                          "window": None}
        assert rl.strip_column_width(3000, widths["narrow"]) == 720
        assert rl.strip_column_width(3000, widths["medium"]) == 900
        assert rl.strip_column_width(3000, widths["wide"]) == 1200
        assert rl.strip_column_width(3000, widths["window"]) == 2960
        # A narrow viewport gives less than the preset; below the minimum
        # the fallback width applies.
        assert rl.strip_column_width(800, widths["wide"]) == 760
        assert rl.strip_column_width(200, widths["window"]) == 800
        assert rl.STRIP_GAPS == {"none": 0, "small": 8}

    def test_page_shrinks_to_column_never_enlarges(self):
        assert rl.strip_page_size((1000, 3000), 500) == (500, 1500)
        assert rl.strip_page_size((400, 600), 800) == (400, 600)
        assert rl.strip_page_size((400, 600), 800, 1.5) == (600, 900)
        assert rl.strip_page_size(None, 800) == (800, 1200)

    def test_offsets_increase_and_total_adds_gaps(self):
        heights = [1200, 12000, 3000, 1, 7000]
        for gap in (0, 1, 8):
            offsets = rl.strip_offsets(heights, gap)
            assert all(b > a for a, b in zip(offsets, offsets[1:]))
            assert rl.strip_height(heights, gap) == (
                sum(heights) + gap * (len(heights) - 1))
            assert offsets[-1] + heights[-1] == rl.strip_height(heights, gap)


# ── Anchor, dominant page, read rule ─────────────────────────────────────


def _strip(heights, gap=1, top=9):
    return rl.strip_offsets(heights, gap, top), list(heights)


class TestAnchor:
    HEIGHTS = [1200, 4800, 2400, 12000, 1800]

    def test_round_trip_and_zoom(self):
        offsets, heights = _strip(self.HEIGHTS)
        zoomed_heights = [h * 2 for h in self.HEIGHTS]
        zoomed, _ = _strip(zoomed_heights)
        for y in (9, 500, 1209, 3000, 9000, 20000, 21000):
            anchor = rl.capture_anchor(offsets, heights, y)
            assert abs(rl.resolve_anchor(offsets, heights, anchor) - y) <= 1
            # At 2x the same page is at the top, at the same fraction.
            y2 = rl.resolve_anchor(zoomed, zoomed_heights, anchor)
            again = rl.capture_anchor(zoomed, zoomed_heights, y2)
            assert again.page == anchor.page
            assert abs((y2 - zoomed[anchor.page])
                       - anchor.offset * zoomed_heights[anchor.page]) <= 1

    def test_gap_anchors_to_the_next_page(self):
        offsets, heights = _strip([100, 100], gap=8, top=0)
        assert rl.capture_anchor(offsets, heights, 104) == rl.Anchor(1, 0.0)

    def test_out_of_range_anchors_clamp(self):
        offsets, heights = _strip(self.HEIGHTS)
        end = offsets[-1] + heights[-1]
        assert rl.capture_anchor(offsets, heights, -50) == rl.Anchor(0, 0.0)
        assert rl.capture_anchor(offsets, heights, end + 99).page == 4
        assert rl.resolve_anchor(offsets, heights, rl.Anchor(99, 0.5)) == \
            offsets[4] + heights[4] // 2
        assert rl.resolve_anchor(offsets, heights, rl.Anchor(-3, -1.0)) == \
            offsets[0]
        assert rl.resolve_anchor(offsets, heights, rl.Anchor(1, 7.0)) == \
            offsets[1] + heights[1]

    def test_dominant_page_is_the_most_visible_ties_go_lower(self):
        offsets, heights = _strip([1000, 1000, 1000], gap=0, top=0)
        assert rl.dominant_page(offsets, heights, 300, 1000) == 0
        assert rl.dominant_page(offsets, heights, 600, 1000) == 1
        assert rl.dominant_page(offsets, heights, 500, 1000) == 0  # tie
        assert rl.dominant_page(offsets, heights, 1900, 300) == 2
        assert rl.visible_range(offsets, heights, 1900, 300) == (1, 2)

    def test_read_rule_tolerance(self):
        offsets, heights = _strip([1000, 1000], gap=0, top=0)
        viewport = 600
        top_at_tolerance = 2000 - viewport - rl.READ_TOLERANCE
        assert rl.strip_read(offsets, heights, top_at_tolerance, viewport)
        assert not rl.strip_read(offsets, heights, top_at_tolerance - 1,
                                 viewport)
        # A chapter shorter than the viewport is read at once.
        short, short_h = _strip([200, 200], gap=0, top=0)
        assert rl.strip_read(short, short_h, 0, 600)
        assert not rl.strip_read([], [], 0, 600)

    def test_legacy_ratio_maps_through_page_heights(self):
        assert rl.page_at_fraction([600] * 6, 0.5) == 3
        assert rl.page_at_fraction([100, 100, 1000], 0.5) == 2
        assert rl.page_at_fraction([600] * 6, 1.0) == 5
        assert rl.page_at_fraction([], 0.5) == 0


# ── Raster size, zoom ladder, pins ───────────────────────────────────────


class TestRaster:
    def test_hidpi_page_gets_one_pixel_per_device_pixel(self):
        assert rl.raster_size((600, 900), (2000, 3000), 2.0) == (1200, 1800)

    def test_enlarged_page_is_capped_at_its_natural_size(self):
        assert rl.raster_size((2000, 3000), (1000, 1500), 2.0) == \
            (1000, 1500)

    @pytest.mark.parametrize("layout, ratio", [
        ((2048, 65535), 1.0), ((2048, 65535), 2.0), ((4096, 131070), 1.0),
        ((1024, 32767), 2.0), ((8192, 262140), 3.0)])
    def test_giant_page_is_capped_at_the_pixel_budget(self, layout, ratio):
        natural = (2048, 65535)
        w, h = rl.raster_size(layout, natural, ratio)
        assert w * h <= rl.RASTER_MAX_PIXELS
        assert w <= natural[0] and h <= natural[1]
        assert abs(w / h - natural[0] / natural[1]) * h <= 1

    def test_unknown_natural_size_only_meets_the_budget(self):
        assert rl.raster_size((600, 900), None, 2.0) == (1200, 1800)
        w, h = rl.raster_size((20000, 30000), None, 1.0)
        assert w * h <= rl.RASTER_MAX_PIXELS and w >= 1 and h >= 1
        assert rl.raster_size((0, 0), None, 1.0) == (1, 1)

    def test_ratio_one_and_no_enlargement_is_the_layout_size(self):
        assert rl.raster_size((600, 900), (2000, 3000), 1.0) == (600, 900)
        assert rl.raster_size((400, 600), (400, 600), 1.0) == (400, 600)


class TestZoomLadder:
    def test_steps_and_clamps(self):
        assert rl.zoom_step(1.0, +1) == pytest.approx(1.10)
        assert rl.zoom_step(1.0, -1) == pytest.approx(0.90)
        assert rl.zoom_step(4.0, +1) == pytest.approx(4.0)
        assert rl.zoom_step(0.5, -1) == pytest.approx(0.5)
        # Between rungs: strictly the next one each way.
        assert rl.zoom_step(1.05, +1) == pytest.approx(1.10)
        assert rl.zoom_step(1.05, -1) == pytest.approx(1.00)
        assert rl.nearest_zoom(1.3) == pytest.approx(1.25)
        assert rl.nearest_zoom(9.0) == pytest.approx(4.0)

    def test_long_strip_gets_a_lower_top_rung(self):
        sizes = [(800, 12000)] * 400   # 4.8M px at 100 %
        top = rl.max_strip_zoom(sizes, 800)
        assert top < 4.0
        heights = [rl.strip_page_size(size, 800, top)[1] for size in sizes]
        assert rl.strip_height(heights) <= rl.STRIP_MAX_HEIGHT
        above = rl.zoom_step(top, +1)
        heights = [rl.strip_page_size(size, 800, above)[1] for size in sizes]
        assert rl.strip_height(heights) > rl.STRIP_MAX_HEIGHT
        assert rl.zoom_step(top, +1, top) == pytest.approx(top)
        assert rl.max_strip_zoom([(400, 600)] * 10, 800) == pytest.approx(4.0)


class TestPins:
    def test_strip_point_stays_under_the_cursor_at_twice_the_zoom(self):
        heights = [1200, 4800, 2400, 12000, 1800]
        point = rl.Anchor(3, 0.4)
        offsets2, heights2 = _strip([h * 2 for h in heights])
        y = rl.strip_pin_scroll(offsets2, heights2, point, 300)
        point_y = offsets2[3] + 0.4 * heights2[3]
        assert abs((point_y - y) - 300) <= 2
        # A pin that would need a negative scroll resolves to 0.
        offsets, heights1 = _strip(heights)
        assert rl.strip_pin_scroll(offsets, heights1, rl.Anchor(0, 0.1),
                                   900) == 0

    def test_centred_content_point_stays_put(self):
        # A point 100 px right of the centre of 1000 px of content, seen at
        # viewport x 400; at 2x the content is 2000 px and the point 200 px
        # from its centre.
        before = rl.centred_pin(1000, 100, 400)
        assert before == 1000 / 2 + 100 - 400
        after = rl.centred_pin(2000, 200, 400)
        assert (2000 / 2 + 200) - after == 400
        assert rl.centred_pin(500, -400, 300) == 0


def test_model_has_no_qt_import():
    path = Path(rl.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        assert not any(name.split(".")[0] == "PySide6" for name in names)

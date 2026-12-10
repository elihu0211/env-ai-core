"""GlyphText 的組合、依行分組的矩形、避開段外的字。"""

import pytest

from rag_ocr_core.pdf.box import Box
from rag_ocr_core.pdf.box import intersects as boxes_intersect
from rag_ocr_core.pdf.glyph_text import Glyph, GlyphText
from rag_ocr_core.pdf.line_grouping import line_groups


def line_rects(glyphs: list[Glyph], obstacles: list[Box] | tuple[Box, ...] = (), **kwargs: object) -> list[Box]:
    return [rect for _, rect in line_groups(glyphs, obstacles, **kwargs)]  # type: ignore[arg-type]


def _glyph(left: float, bottom: float, right: float, top: float, *, page: int = 1, line: Box | None = None) -> Glyph:
    box = (left, bottom, right, top)
    return Glyph(page, box, line or box)


def _row(y: float, xs: list[float], *, width: float = 10, page: int = 1) -> list[Glyph]:
    """同一行的字：底 y、高 10、行高帶 y-2～y+12。"""
    return [_glyph(x, y, x + width, y + 10, page=page, line=(x, y - 2, x + width, y + 12)) for x in xs]


def _text(glyphs: list[Glyph | None]) -> GlyphText:
    return GlyphText("".join("字" if g else " " for g in glyphs), tuple(glyphs))


def test_glyph_text_requires_one_glyph_slot_per_char() -> None:
    with pytest.raises(ValueError, match="字框"):
        GlyphText("ab", (None,))


def test_join_inserts_separator_without_glyphs() -> None:
    a = GlyphText("甲", (_glyph(0, 0, 1, 1),))
    b = GlyphText("乙", (_glyph(2, 0, 3, 1),))
    joined = GlyphText.join("\n", [a, b])
    assert joined.text == "甲\n乙"
    assert joined.glyphs == (a.glyphs[0], None, b.glyphs[0])
    assert (GlyphText.plain("【表格】") + a).glyphs == (None, None, None, None, a.glyphs[0])
    assert joined.slice(2, 3) == b


def test_same_line_merges_into_one_rect() -> None:
    assert line_rects(_row(100, [0, 10, 20])) == [(0, 100, 30, 110)]


def test_wrapping_back_to_the_left_starts_a_new_line() -> None:
    glyphs = _row(100, [0, 10, 20]) + _row(80, [0, 10])
    assert line_rects(glyphs) == [(0, 100, 30, 110), (0, 80, 20, 90)]


def test_flat_glyph_stays_on_its_line() -> None:
    """「一」「，」的緊框很扁，但行高帶與整行相同，不能被切成另一行。"""
    flat = _glyph(10, 104, 20, 105, line=(10, 98, 20, 112))
    glyphs = [_row(100, [0])[0], flat, _row(100, [20])[0]]
    assert line_rects(glyphs) == [(0, 100, 30, 110)]


def test_wide_empty_gap_stays_one_line() -> None:
    """同一行字距再寬，中間沒有別人的字，仍是一個反白，空白留在矩形裡。"""
    assert line_rects(_row(100, [0, 10, 60, 70])) == [(0, 100, 80, 110)]


def test_gap_holding_another_glyphs_starts_a_new_rect() -> None:
    """縫裡有段外字（表格同列的另一格）才分開，反白不蓋過那一格。"""
    other: Box = (30, 100, 40, 110)
    assert line_rects(_row(100, [0, 10, 60, 70]), [other]) == [(0, 100, 20, 110), (60, 100, 80, 110)]


def test_overlapping_glyph_order_does_not_break_the_line() -> None:
    """緊排的中文字框互相重疊、後一字左緣甚至在前一字左緣之前，仍是同一行（比中心不比左緣）。"""
    glyphs = [_glyph(0, 100, 12, 110, line=(0, 98, 12, 112)), _glyph(-1, 100, 20, 110, line=(-1, 98, 20, 112))]
    assert len(line_rects(glyphs)) == 1


def test_rect_is_clipped_away_from_an_overlapping_neighbour() -> None:
    """前一句的最後一字與這句第一字緊框重疊：矩形左緣收到鄰字右緣，框內只剩這句的字。"""
    neighbour: Box = (0, 100, 12, 110)
    members = _row(100, [10, 20])
    [rect] = line_rects(members, [neighbour])
    assert rect == (12, 100, 30, 110)
    assert not boxes_intersect(rect, neighbour)
    assert all(boxes_intersect(rect, g.box) for g in members)


def test_obstacle_inside_the_line_does_not_split_it() -> None:
    """段外的字夾在這一行中間：仍是一個矩形（整行聯集），不對半切成方塊。"""
    members = _row(100, [0, 10, 20, 30])
    intruder: Box = (18, 103, 22, 107)
    assert line_rects(members, [intruder]) == [(0, 100, 40, 110)]


def test_fully_covered_glyph_falls_back_to_its_own_box() -> None:
    """鄰欄的字整個蓋過這個字：任何矩形都分不開，退回這個字的緊框（交給驗收列為反例）。"""
    comma = _glyph(226.5, 582.7, 228.4, 585.9)
    cover: Box = (226.4, 579.4, 244.9, 589.1)
    assert line_rects([comma], [cover]) == [comma.box]


def test_other_lines_of_the_same_span_are_not_covered_twice() -> None:
    """一格裡的兩行：第一行的外框蓋到第二行的字時要收邊，同一個字不被兩個矩形各算一次。"""
    first = _row(100, [0, 10, 20])
    second = [_glyph(5, 92, 15, 104, line=(5, 90, 15, 104))]
    rects = line_rects(first + second)
    assert len(rects) == 2
    assert not boxes_intersect(rects[0], second[0].box)


def test_next_line_first_char_below_left_clips_the_bottom_not_the_left() -> None:
    """句末「，」換行：下一行行首字的緊框伸進這一行矩形的左下角。收左緣會切掉段內的字，要收下緣。"""
    members = _row(100, [50, 60, 70])
    next_line_first: Box = (40, 92, 58, 101)
    [rect] = line_rects(members, [next_line_first])
    assert not boxes_intersect(rect, next_line_first)
    assert rect[0] == 50
    assert rect[1] == 101


def test_rect_never_spans_glyphs_out_of_page_order() -> None:
    """同一行相鄰的兩格，切片順序與頁內字序相反：分成兩個矩形，pdfium 回傳框內文字的順序才會跟切片一樣。"""
    left, right = _row(100, [0, 10])
    assert len(line_rects([right, left][::-1], order=[5, 2])) == 2
    assert len(line_rects([left, right], order=[2, 5])) == 1

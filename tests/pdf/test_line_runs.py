"""逐行座標：由同一份逐字序列記下每一行，句子以字元區間取矩形、避開段外的字、跨頁分段；
另以 pdfium 的真實文字層驗證取出的矩形。"""

import pypdfium2 as pdfium
import pytest
from _pdf_fixtures import lines_pdf

from rag_ocr_core.pdf.box import Box
from rag_ocr_core.pdf.box import intersects as boxes_intersect
from rag_ocr_core.pdf.glyph_text import Glyph, GlyphText
from rag_ocr_core.pdf.glyphs import text_layer_glyphs
from rag_ocr_core.pdf.line_runs import line_runs, region_run, sentence_rects, shift_runs


def _glyph(left: float, bottom: float, right: float, top: float, *, page: int = 1, line: Box | None = None) -> Glyph:
    box = (left, bottom, right, top)
    return Glyph(page, box, line or box)


def _row(y: float, xs: list[float], *, width: float = 10, page: int = 1) -> list[Glyph]:
    """同一行的字：底 y、高 10、行高帶 y-2～y+12。"""
    return [_glyph(x, y, x + width, y + 10, page=page, line=(x, y - 2, x + width, y + 12)) for x in xs]


def _text(glyphs: list[Glyph | None]) -> GlyphText:
    return GlyphText("".join("字" if g else " " for g in glyphs), tuple(glyphs))


def _rects(text: GlyphText, start: int, end: int, page: GlyphText | None = None) -> list[tuple[int, tuple[Box, ...]]]:
    return sentence_rects(line_runs(text, page), start, end)


def test_runs_split_by_page_and_skip_unglyphed_chars() -> None:
    page1 = _row(100, [0, 10], page=1)
    page2 = _row(700, [0, 10], page=2)
    text = _text([None, page1[0], page1[1], None, page2[0], page2[1], None])
    runs = line_runs(text)
    assert [(r.page, r.start, r.end) for r in runs] == [(1, 1, 3), (2, 4, 6)]
    assert _rects(text, 0, len(text)) == [(1, ((0, 100, 20, 110),)), (2, ((0, 700, 20, 710),))]


def test_a_region_paints_the_whole_box_for_any_sentence() -> None:
    text = "【流程圖】甲\n乙"
    box = (10.0, 20.0, 110.0, 80.0)
    run = region_run(3, text, box)
    assert (run.page, run.start, run.end, run.rect) == (3, 0, len(text), box)
    assert len(run.edges) == len(text)
    assert sentence_rects((run,), 6, 7) == [(3, (box,))]


def test_synthetic_text_has_no_runs() -> None:
    assert line_runs(GlyphText.plain("【表格】")) == ()
    assert sentence_rects((), 0, 4) == []


def test_a_sentence_on_part_of_a_line_takes_its_own_left_and_right_edges() -> None:
    text = _text(list(_row(100, [0, 10, 20, 30])))
    assert _rects(text, 1, 3) == [(1, ((10, 100, 30, 110),))]
    assert _rects(text, 0, 4) == [(1, ((0, 100, 40, 110),))]  # 整行就是整行矩形


def test_region_avoids_neighbours_on_the_page() -> None:
    line = _row(100, [0, 10, 20, 30])
    page = _text(list(line))
    [(_, (rect,))] = _rects(page.slice(1, 3), 0, 2, page)
    assert rect == (10, 100, 30, 110)
    # 鄰字與這一段只有邊相接（零面積），pdfium 不算在框內，不必再收。
    assert not boxes_intersect(rect, line[0].box)
    assert not boxes_intersect(rect, line[3].box)


def test_ocr_line_stays_one_rect_when_char_boxes_overlap_their_neighbours() -> None:
    """辨字的單字框彼此貼合甚至重疊：以字中心判定框內外，整行仍是一個矩形，框內恰好是這一段的字中心。"""
    boxes = [
        (0.0, 100.0, 12.0, 112.0),
        (10.0, 100.0, 22.0, 112.0),
        (20.0, 100.0, 32.0, 112.0),
        (30.0, 100.0, 42.0, 112.0),
    ]
    page = GlyphText("甲乙丙丁", tuple(Glyph(1, box, box, ocr=True) for box in boxes))
    [(_, (rect,))] = _rects(page.slice(1, 3), 0, 2, page)
    centers = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in boxes]
    inside = [rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3] for x, y in centers]
    assert inside == [False, True, True, False]


def test_glyph_nested_in_an_outside_glyph_is_not_drawn() -> None:
    """「，」的緊框整個落在下一行行首字的框裡：pdfium 不可能只框出其中一個，這個字不畫。"""
    members = _row(100, [0, 10])
    comma = _glyph(20.5, 102, 22.5, 105, line=(20, 98, 30, 112))
    cover = _glyph(20.0, 101, 38.0, 111)
    page = GlyphText("甲乙，部", (*members, comma, cover))
    assert _rects(page.slice(0, 3), 0, 3, page) == [(1, ((0, 100, 20, 110),))]


def test_overprinted_duplicate_outside_the_region_makes_the_member_inseparable() -> None:
    """同一位置疊印兩次的字（框完全相同、但是另一個字）：以字的身分分段內段外，不以座標。"""
    first = _row(100, [0, 10])
    duplicate = Glyph(1, first[1].box, first[1].line_box)
    page = GlyphText("甲乙乙", (*first, duplicate))
    assert _rects(page.slice(0, 2), 0, 2, page) == [(1, ((0, 100, 10, 110),))]


def test_rect_avoids_a_member_that_is_not_drawn() -> None:
    """不畫的段內字（與段外字分不開）也要避開：鄰字的矩形蓋到它，框內就多出一個字。"""
    comma = _glyph(10.5, 102, 12.5, 105)
    gai = _glyph(10.0, 100, 22.0, 110, line=(10, 98, 22, 112))
    wei = _glyph(20.0, 100, 32.0, 110, line=(20, 98, 32, 112))
    page = GlyphText("，該違", (comma, gai, wei))
    [(_, (rect,))] = _rects(page.slice(1, 3), 0, 2, page)
    assert not boxes_intersect(rect, gai.box)
    assert boxes_intersect(rect, wei.box)


def test_shifted_runs_point_at_the_chunk_text() -> None:
    region = _text(list(_row(100, [0, 10])))
    [run] = shift_runs(line_runs(region), 5)
    assert (run.start, run.end) == (5, 7)
    assert sentence_rects([run], 0, 5) == []
    assert sentence_rects([run], 5, 7) == [(1, ((0, 100, 20, 110),))]


# ── 與 pdfium 真實文字層的整合：矩形必須恰好框住該段字 ─────────────────────────────────────

_PDF_LINES: list[tuple[float, float, str]] = [(100, 700, "Hello World"), (100, 670, "Second line")]


def _pdf_page() -> pdfium.PdfPage:
    return pdfium.PdfDocument(lines_pdf(_PDF_LINES))[0]


@pytest.mark.parametrize(("start", "end"), [(6, 11), (0, 5), (6, 19)])
def test_span_rects_bound_exactly_the_span_text(start: int, end: int) -> None:
    page = _pdf_page()
    glyphs = text_layer_glyphs(page, 1)
    textpage = page.get_textpage()
    got = "".join(
        textpage.get_text_bounded(left=r[0], bottom=r[1], right=r[2], top=r[3])
        for _, rects in sentence_rects(line_runs(glyphs, glyphs), start, end)
        for r in rects
    )
    assert "".join(got.split()) == "".join(glyphs.text[start:end].split())

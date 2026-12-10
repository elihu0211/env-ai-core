"""pdf_has_no_text_layer：影像 PDF（無文字層）與有文字層 PDF 的判定。"""

import io
import unicodedata

import pypdfium2 as pdfium
import pytest
from _pdf_fixtures import (
    blank_page_pdf,
    cid_pdf,
    digits_pdf,
    english_pdf,
    form_xobject_pdf,
    half_garbled_pdf,
    middle_scan_pdf,
    mixed_scan_pdf,
    mostly_usable_pdf,
    punctuation_pdf,
    text_pdf,
    text_with_image_pdf,
    trailing_blank_pdf,
)

from rag_ocr_core.pdf.text_layer import page_has_usable_text, pdf_has_no_text_layer


def test_blank_pages_are_image_only() -> None:
    assert pdf_has_no_text_layer(blank_page_pdf(pages=5)) is True


def test_pdf_with_text_is_not_image_only() -> None:
    assert pdf_has_no_text_layer(text_pdf()) is False


def test_mixed_scan_is_routed_to_ocr() -> None:
    assert pdf_has_no_text_layer(mixed_scan_pdf()) is True


def test_trailing_blank_page_stays_plain_text() -> None:
    assert pdf_has_no_text_layer(trailing_blank_pdf()) is False


def test_form_xobject_page_does_not_crash_image_probe() -> None:
    assert pdf_has_no_text_layer(form_xobject_pdf()) is False


def test_middle_page_scan_is_routed_to_ocr() -> None:
    assert pdf_has_no_text_layer(middle_scan_pdf()) is True


def test_usable_text_with_image_stays_plain_text() -> None:
    assert pdf_has_no_text_layer(text_with_image_pdf()) is False


def test_half_garbled_text_is_routed_to_ocr() -> None:
    assert pdf_has_no_text_layer(half_garbled_pdf()) is True


def test_cid_placeholder_is_routed_to_ocr() -> None:
    assert pdf_has_no_text_layer(cid_pdf()) is True


def test_punctuation_page_is_routed_to_ocr() -> None:
    assert pdf_has_no_text_layer(punctuation_pdf()) is True


def test_mostly_usable_text_stays_plain_text() -> None:
    assert pdf_has_no_text_layer(mostly_usable_pdf()) is False


def test_english_and_digits_stay_plain_text() -> None:
    assert pdf_has_no_text_layer(english_pdf()) is False
    assert pdf_has_no_text_layer(digits_pdf()) is False


def test_unreadable_pdf_raises_for_caller_to_degrade() -> None:
    with pytest.raises(pdfium.PdfiumError):
        pdf_has_no_text_layer(b"%PDF-1.4 not really a pdf")


def test_accepts_a_file_path(tmp_path) -> None:
    path = tmp_path / "scan.pdf"
    path.write_bytes(blank_page_pdf())
    assert pdf_has_no_text_layer(path) is True


class _NoWholeRead(io.BytesIO):
    """整份讀取（read() 不帶大小）直接失敗：釘住「大檔不整份載入記憶體」。"""

    def read(self, size: int | None = -1) -> bytes:
        if size is None or size < 0:
            raise AssertionError("不可整份讀進記憶體")
        return super().read(size)


def test_stream_source_is_never_read_whole():
    assert pdf_has_no_text_layer(_NoWholeRead(blank_page_pdf(pages=5))) is True
    assert pdf_has_no_text_layer(_NoWholeRead(text_pdf())) is False
    assert pdf_has_no_text_layer(_NoWholeRead(mixed_scan_pdf())) is True
    assert pdf_has_no_text_layer(_NoWholeRead(trailing_blank_pdf())) is False
    assert pdf_has_no_text_layer(_NoWholeRead(middle_scan_pdf())) is True


def test_stream_and_bytes_agree():
    samples = (
        blank_page_pdf(pages=2),
        text_pdf(),
        mixed_scan_pdf(),
        trailing_blank_pdf(),
        middle_scan_pdf(),
        text_with_image_pdf(),
        half_garbled_pdf(),
        punctuation_pdf(),
    )
    for data in samples:
        assert pdf_has_no_text_layer(io.BytesIO(data)) == pdf_has_no_text_layer(data)


# 字型 ToUnicode 對錯到與預期用字無關的合法 Unicode（緬甸文、僧伽羅文、泰文、阿拉伯文…）：合成的亂碼文字層頁
# （含夾了英數的表格頁）。舊判準只看私用區／U+FFFD／未指派字，這些頁都被當成可用文字層。
_MYANMAR = (0x1000, 0x102A)
_SINHALA = (0x0D85, 0x0DC6)
_THAI = (0x0E01, 0x0E30)
_ARABIC = (0x0620, 0x064A)
_TIBETAN = (0x0F40, 0x0F6C)
_ETHIOPIC = (0x1200, 0x1248)


def _unrelated_script_text(blocks: list[tuple[int, int]], length: int, tail: str = "") -> str:
    """從無關文字區塊取已指派字元，以固定步長取樣（不用亂數，測試可重現）。"""
    pool = [
        chr(cp)
        for lo, hi in blocks
        for cp in range(lo, hi + 1)
        if unicodedata.category(chr(cp)) in {"Lo", "Lu", "Ll", "Nd"}
    ]
    return "".join(pool[(i * 7) % len(pool)] for i in range(length)) + tail


_GARBLED_PAGES = [
    _unrelated_script_text([_MYANMAR, _SINHALA], 70),
    _unrelated_script_text([_THAI, _ARABIC, _TIBETAN], 60, tail="2024.01.31"),
    _unrelated_script_text([_ETHIOPIC, _MYANMAR, _ARABIC], 50, tail="/3"),
]
# 一般文字層：中文內文、密排表格的數字與地址、Wingdings 項目符號（私用區）、英數混排、符號。
_USABLE_PAGES = [
    "本季營運報告已彙整各分區的銷售項目，主要成長來自線上通路、會員方案、季節商品與配送服務。",
    "A130110-B01北區中山路新興街第三大道北上3線225.5公里113111110完成23.824",
    "年度採購作業參考指引第9版附件",
    "DOC-SEC-3-10系統管理程序書V1.4（■內部□限閱）μg/m³≧30→結果",
]


@pytest.mark.parametrize("text", _GARBLED_PAGES)
def test_text_layer_mapped_to_unrelated_scripts_needs_ocr(text: str) -> None:
    from _pdf_fixtures import unicode_text_pdf

    assert pdf_has_no_text_layer(unicode_text_pdf(text)) is True
    assert page_has_usable_text(pdfium.PdfDocument(unicode_text_pdf(text))[0]) is False


@pytest.mark.parametrize("text", _USABLE_PAGES)
def test_corpus_text_layer_stays_usable(text: str) -> None:
    from _pdf_fixtures import unicode_text_pdf

    assert pdf_has_no_text_layer(unicode_text_pdf(text)) is False
    assert page_has_usable_text(pdfium.PdfDocument(unicode_text_pdf(text))[0]) is True


# ── 大圖＋零星標註：影像覆蓋 ≥0.5 且文字層 ≤150 字的頁，主體在圖裡，改走辨字 ─────────────────────────────


def _usable(**kwargs: object) -> bool:
    from _pdf_fixtures import image_page_pdf

    return page_has_usable_text(pdfium.PdfDocument(image_page_pdf(**kwargs))[0])  # type: ignore[arg-type]


def test_full_page_image_with_a_caption_needs_ocr() -> None:
    assert _usable(text="Figure 1 weekly progress chart") is False


def test_image_page_text_limit_is_150_visible_chars() -> None:
    assert _usable(text="a" * 150) is False
    assert _usable(text="a" * 151) is True  # 文字為主的頁：圖只是插圖，辨字會丟掉原生字框


def test_image_coverage_limit_is_half_the_page() -> None:
    assert _usable(text="caption", coverage=0.55) is False
    assert _usable(text="caption", coverage=0.45) is True


def test_small_figure_on_a_text_page_keeps_the_text_layer() -> None:
    assert _usable(text="a" * 140, coverage=0.2) is True


# ── 路徑字：中文是向量路徑畫的，文字層只剩零星數字與英文，字形大小的路徑數遠多於文字層字數 ─────────────────────


def _vector_page_usable(*, shapes: int, text: str = "") -> bool:
    from _pdf_fixtures import path_shapes_pdf

    return page_has_usable_text(pdfium.PdfDocument(path_shapes_pdf(shapes=shapes, text=text))[0])


def test_page_drawn_in_glyph_sized_paths_with_a_sliver_of_text_needs_ocr() -> None:
    assert _vector_page_usable(shapes=400, text="XIV BOD 65% CH6.3") is False


def test_few_glyph_sized_paths_do_not_trigger_ocr() -> None:
    # 表格框線、項目符號這種零星圖形，文字層才是主體。
    assert _vector_page_usable(shapes=60, text="a" * 20) is True


def test_text_page_with_many_decorations_keeps_the_text_layer() -> None:
    # 路徑多、但文字層字數更多：圖表頁，文字層才是主體，辨字會丟掉原生字框。
    assert _vector_page_usable(shapes=200, text="a" * 400) is True


def test_path_glyph_rule_needs_both_a_minimum_count_and_more_paths_than_text() -> None:
    assert _vector_page_usable(shapes=99, text="a") is True
    assert _vector_page_usable(shapes=100, text="a") is False
    assert _vector_page_usable(shapes=150, text="a" * 150) is False
    assert _vector_page_usable(shapes=150, text="a" * 151) is True


def test_text_layer_stuffed_beyond_page_is_not_usable_and_flagged_overloaded() -> None:
    from _pdf_fixtures import overloaded_text_layer_pdf

    from rag_ocr_core.pdf.text_layer import _MAX_TEXT_LAYER_CHARS, text_layer_overloaded

    page = pdfium.PdfDocument(overloaded_text_layer_pdf(_MAX_TEXT_LAYER_CHARS + 1))[0]
    assert text_layer_overloaded(page) is True
    assert page_has_usable_text(page) is False


def test_text_layer_at_the_limit_is_still_usable() -> None:
    from _pdf_fixtures import overloaded_text_layer_pdf

    from rag_ocr_core.pdf.text_layer import _MAX_TEXT_LAYER_CHARS, text_layer_overloaded

    page = pdfium.PdfDocument(overloaded_text_layer_pdf(_MAX_TEXT_LAYER_CHARS))[0]
    assert text_layer_overloaded(page) is False


def test_chart_page_whose_chinese_is_in_the_text_layer_keeps_it_even_with_many_dots() -> None:
    """散布圖的資料點是字形大小的路徑，但圖說與標題的中文在文字層裡：中文不是路徑畫的，不辨字。"""
    from _pdf_fixtures import path_shapes_with_cjk_text_pdf

    page = pdfium.PdfDocument(path_shapes_with_cjk_text_pdf(shapes=400, cjk_text="圖示例數值偏差比例分佈圖"))[0]
    assert page_has_usable_text(page) is True


def test_a_page_with_only_a_few_cjk_chars_in_the_text_layer_is_still_path_drawn() -> None:
    from _pdf_fixtures import path_shapes_with_cjk_text_pdf

    page = pdfium.PdfDocument(path_shapes_with_cjk_text_pdf(shapes=400, cjk_text="圖表"))[0]
    assert page_has_usable_text(page) is False

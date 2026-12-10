"""跨頁重複的頁首頁尾：頁緣帶內、整份文件重複出現的行，從逐字序列拿掉。

版面模型（Docling）漏標的頁首頁尾仍會進切片，這一層用「重複」補上：判準是證據（同一行在好幾頁的頁緣帶出現），
不是寫死的頁面位置；頁緣帶依顯示座標（頁高、/Rotate 都換算過）。
"""

from collections.abc import Sequence

import pypdfium2 as pdfium
from _pdf_fixtures import lines_pdf

from rag_ocr_core.pdf.glyphs import PageFrame, text_layer_glyphs
from rag_ocr_core.pdf.page_furniture import MIN_PAGES, RepeatedFurniture, detect_repeated_furniture
from rag_ocr_core.pdf.text_geometry import Glyph, GlyphText

PORTRAIT = PageFrame((0.0, 0.0, 600.0, 800.0), 0)
HEADER = "年度工作報告"


def _lines(page: int, rows: Sequence[tuple[str, float]], frame: PageFrame = PORTRAIT) -> GlyphText:
    """每列 (文字, 顯示座標 y)：從 x=100 起、每字 10pt 寬排成一行，行尾接沒有字框的換行。"""
    out = GlyphText.plain("")
    for text, y in rows:
        glyphs = []
        for i, _ch in enumerate(text):
            box = frame.to_user_box(100 + 10 * i, y, 100 + 10 * i + 9, y + 9)
            glyphs.append(Glyph(page, box, box))
        out = out + GlyphText(text, tuple(glyphs)) + GlyphText.plain("\n")
    return out


def _furniture(pages: dict[int, GlyphText], frame: PageFrame = PORTRAIT) -> RepeatedFurniture:
    return detect_repeated_furniture((page, glyphs, frame) for page, glyphs in pages.items())


def test_a_header_repeated_on_enough_pages_is_stripped_from_every_page() -> None:
    pages = {n: _lines(n, [(HEADER, 20.0), (f"第{n}頁的正文", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    furniture = _furniture(pages)
    stripped = furniture.strip(pages[1], 1, PORTRAIT)
    assert stripped.text == "第1頁的正文\n"
    assert len(stripped.glyphs) == len(stripped.text)


def test_page_numbers_are_the_same_line_whatever_the_number() -> None:
    pages = {n: _lines(n, [(f"第{n}頁，共9頁", 770.0), ("正文", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages).strip(pages[2], 2, PORTRAIT).text == "正文\n"


def test_roman_numeral_page_numbers_are_page_numbers() -> None:
    numerals = ["I", "II", "III"]
    pages = {n: _lines(n, [(f"~{numerals[n - 1]}~", 770.0), ("正文", 300.0)]) for n in range(1, 4)}
    assert _furniture(pages).strip(pages[3], 3, PORTRAIT).text == "正文\n"


def test_a_line_seen_on_too_few_pages_is_content() -> None:
    pages = {n: _lines(n, [(HEADER, 20.0), ("正文", 300.0)]) for n in range(1, MIN_PAGES)}
    assert _furniture(pages).strip(pages[1], 1, PORTRAIT).text == f"{HEADER}\n正文\n"


def test_the_same_line_in_the_page_body_is_content() -> None:
    pages = {n: _lines(n, [(HEADER, 20.0), ("正文", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    pages[2] = _lines(2, [(HEADER, 400.0), ("正文", 300.0)])
    kept = _furniture(pages).strip(pages[2], 2, PORTRAIT)
    assert kept.text == f"{HEADER}\n正文\n"


def test_a_repeated_line_inside_a_keep_out_box_is_content() -> None:
    # 版面把這一帶判成表格：跨頁重複的表頭是內容，不是頁首。
    pages = {n: _lines(n, [(HEADER, 20.0), ("正文", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    table = PORTRAIT.to_user_box(0, 0, 600, 60)
    assert _furniture(pages).strip(pages[1], 1, PORTRAIT, keep_out=[table]).text == f"{HEADER}\n正文\n"


def test_margin_band_follows_the_displayed_page_not_the_user_space_axes() -> None:
    # 旋轉 270 度的 842×595：顯示上的頁首在使用者空間是靠右（x 大）的一條，不是 y 大的一條。
    frame = PageFrame((0.0, 0.0, 842.0, 595.0), 270)
    pages = {n: _lines(n, [(HEADER, 15.0), (f"正文{n}", 200.0)], frame) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages, frame).strip(pages[1], 1, frame).text == "正文1\n"


def test_band_height_follows_the_page_height_not_a_fixed_a4() -> None:
    # 高 1200pt 的大圖紙：顯示座標 y=800 在頁面中段，是正文，不是頁尾。
    tall = PageFrame((0.0, 0.0, 600.0, 1200.0), 0)
    pages = {n: _lines(n, [(HEADER, 800.0), ("正文", 300.0)], tall) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages, tall).strip(pages[1], 1, tall).text == f"{HEADER}\n正文\n"


def test_a_header_of_several_lines_is_stripped_whole() -> None:
    pages = {n: _lines(n, [("機關名稱", 12.0), (HEADER, 32.0), (f"正文{n}", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages).strip(pages[2], 2, PORTRAIT).text == "正文2\n"


def test_repeated_lines_that_run_on_into_the_body_are_content() -> None:
    # 表格列或貼著頁緣的表單欄位：一行接一行走進正文，整塊沒有與正文隔開，重複也不是頁首。
    rows = [("欄位甲", 12.0), ("欄位乙", 24.0), ("欄位丙", 36.0), ("欄位丁", 48.0), ("欄位戊", 60.0), ("欄位己", 72.0)]
    pages = {n: _lines(n, rows) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages).strip(pages[1], 1, PORTRAIT).text == "".join(f"{text}\n" for text, _ in rows)


def test_a_header_line_inside_a_keep_out_box_is_content() -> None:
    pages = {n: _lines(n, [("機關名稱", 12.0), (HEADER, 32.0), ("正文", 300.0)]) for n in range(1, MIN_PAGES + 1)}
    table = PORTRAIT.to_user_box(0, 25, 600, 60)  # 蓋住第二行
    stripped = _furniture(pages).strip(pages[1], 1, PORTRAIT, keep_out=[table])
    assert stripped.text == f"{HEADER}\n正文\n"


def test_a_page_with_only_furniture_strips_to_nothing() -> None:
    pages = {n: _lines(n, [(HEADER, 20.0)]) for n in range(1, MIN_PAGES + 1)}
    assert _furniture(pages).strip(pages[1], 1, PORTRAIT).text == ""


def test_detection_reads_a_real_pdf_text_layer() -> None:
    pdf = pdfium.PdfDocument.new()
    try:
        for n in range(1, 5):
            src = pdfium.PdfDocument(
                lines_pdf([(100, 770, "Quarterly Report"), (100, 400, f"Body of page {n}"), (300, 30, f"- {n} -")])
            )
            pdf.import_pages(src, pages=[0])
            src.close()
        frames = [(i + 1, pdf[i]) for i in range(len(pdf))]
        furniture = detect_repeated_furniture(
            (no, text_layer_glyphs(page, no), PageFrame.of(page)) for no, page in frames
        )
        no, page = frames[2]
        stripped = furniture.strip(text_layer_glyphs(page, no), no, PageFrame.of(page))
    finally:
        pdf.close()
    assert stripped.text.strip() == "Body of page 3"

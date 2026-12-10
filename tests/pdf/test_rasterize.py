from pathlib import Path

import pypdfium2 as pdfium
from _pdf_fixtures import middle_scan_pdf

from rag_ocr_core.pdf.rasterize import rasterize_pages


def _chars(path: Path, page_no: int) -> int:
    with pdfium.PdfDocument(str(path)) as pdf:
        text_page = pdf[page_no - 1].get_textpage()
        try:
            return text_page.count_chars()
        finally:
            text_page.close()


def test_rasterized_page_has_no_text_layer_and_keeps_size_and_order(tmp_path: Path) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(middle_scan_pdf())
    dest = tmp_path / "out.pdf"

    rasterize_pages(source, dest, frozenset({3}), scale=1)

    with pdfium.PdfDocument(str(dest)) as pdf:
        assert len(pdf) == 5
        assert pdf[2].get_size() == (200.0, 200.0)
    assert _chars(source, 3) > 0
    assert _chars(dest, 3) == 0


def test_other_pages_keep_their_text_layer(tmp_path: Path) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(middle_scan_pdf())
    dest = tmp_path / "out.pdf"

    rasterize_pages(source, dest, frozenset({3}), scale=1)

    for page_no in (1, 4, 5):
        assert _chars(dest, page_no) == _chars(source, page_no) > 0


def test_rasterized_page_still_renders_its_visible_content(tmp_path: Path) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(middle_scan_pdf())
    dest = tmp_path / "out.pdf"

    rasterize_pages(source, dest, frozenset({1}), scale=2)

    with pdfium.PdfDocument(str(dest)) as pdf:
        image = pdf[0].render(scale=1).to_pil().convert("L")
    assert image.getextrema()[0] < 128  # 原頁的黑字還在點陣裡

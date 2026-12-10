"""整份 PDF 逐頁讀取。PDF 是合成的，converter 用替身，不載入模型。"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pypdfium2 as pdfium
import pytest
from docling.datamodel.base_models import InputFormat

from rag_ocr_core.ingest import document
from rag_ocr_core.ingest.docling_layout import TableStructure
from rag_ocr_core.ingest.docling_ocr import OCR_KIND
from rag_ocr_core.ingest.document import DocumentReader, LowConfidenceLine, UnreadRegion


def cell(text: str, confidence: float, *, from_ocr: bool = True) -> SimpleNamespace:
    return SimpleNamespace(text=text, confidence=confidence, from_ocr=from_ocr)


def region(label: str, cells: list[Any], *, covered: float = 0.0) -> SimpleNamespace:
    bbox = SimpleNamespace(as_tuple=lambda: (1.0, 2.0, 3.0, 4.0), intersection_over_self=lambda other: covered)
    return SimpleNamespace(label=SimpleNamespace(value=label), cells=cells, bbox=bbox)


class Converter:
    """每次 convert 回同一組格子與區塊，並記下（頁碼, 要辨字的頁）。"""

    def __init__(self, cells: list[Any], regions: list[Any], status: str = "success") -> None:
        self.cells, self.regions, self.status = cells, regions, status
        self.calls: list[tuple[int, frozenset[int] | None]] = []
        self.options = SimpleNamespace(_job=None)
        pipeline = SimpleNamespace(ocr_options=self.options)
        self.format_to_options = {InputFormat.PDF: SimpleNamespace(pipeline_options=pipeline)}

    def convert(self, source: Path, *, page_range: tuple[int, int], raises_on_error: bool) -> SimpleNamespace:
        self.calls.append((page_range[0], self.options._job.ocr_pages))
        page = SimpleNamespace(
            cells=self.cells, predictions=SimpleNamespace(layout=SimpleNamespace(clusters=self.regions))
        )
        return SimpleNamespace(
            pages=[page],
            status=SimpleNamespace(value=self.status),
            document=SimpleNamespace(export_to_markdown=lambda: "# 合成"),
        )


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    """兩頁空白：沒有文字層，都要辨字。"""
    target = tmp_path / "blank.pdf"
    doc = pdfium.PdfDocument.new()
    doc.new_page(200, 200)
    doc.new_page(200, 200)
    doc.save(str(target))
    doc.close()
    return target


def reader_with(monkeypatch: pytest.MonkeyPatch, converter: Converter) -> DocumentReader:
    monkeypatch.setattr(document, "_build_converter", lambda *_args, **_kwargs: converter)
    return DocumentReader(engine=SimpleNamespace(recognize=lambda image: None), min_score=0.8)


def _pipeline(converter: Any) -> Any:
    return converter.format_to_options[InputFormat.PDF].pipeline_options


def test_the_real_converter_holds_the_plugin_options() -> None:
    from docling.datamodel.pipeline_options import GraniteVisionTableStructureOptions, TableFormerMode

    built = document._build_converter()
    assert document._live_ocr_options(built).kind == OCR_KIND
    assert isinstance(_pipeline(built).table_structure_options, GraniteVisionTableStructureOptions)
    chosen = _pipeline(document._build_converter(TableStructure.ACCURATE)).table_structure_options
    assert chosen.mode is TableFormerMode.ACCURATE


def test_pages_without_a_usable_text_layer_are_recognized(monkeypatch: pytest.MonkeyPatch, pdf: Path) -> None:
    converter = Converter([], [])
    usable = iter([False, True])  # 第 1 頁要辨字、第 2 頁用文字層
    monkeypatch.setattr(document, "page_has_usable_text", lambda page: next(usable))

    pages = list(reader_with(monkeypatch, converter).read(pdf))

    assert [(page.number, page.scanned) for page in pages] == [(1, True), (2, False)]
    assert converter.calls == [(1, frozenset({1})), (2, frozenset())]
    assert converter.options._job is None


def test_page_numbers_outside_the_document_are_skipped(monkeypatch: pytest.MonkeyPatch, pdf: Path) -> None:
    pages = reader_with(monkeypatch, Converter([], [])).read(pdf, range(2, 9))

    assert [page.number for page in pages] == [2]


def test_review_items_are_low_confidence_lines_and_unread_regions(monkeypatch: pytest.MonkeyPatch, pdf: Path) -> None:
    clear, faint, layer = cell("清楚", 0.8), cell("模糊", 0.79), cell("文字層", 0.1, from_ocr=False)
    regions = [
        region("text", [clear, faint]),
        region("section_header", [], covered=1.0),  # 已有字的區塊蓋住，是多框
        region("picture", [], covered=1.0),
    ]
    converter = Converter([clear, faint, layer], regions, status="partial_success")

    (page,) = reader_with(monkeypatch, converter).read(pdf, [1])

    assert page.text == "清楚模糊文字層"
    assert page.markdown == "# 合成"
    assert page.low_confidence == (LowConfidenceLine("模糊", 0.79),)
    assert page.unread == (UnreadRegion("picture", (1.0, 2.0, 3.0, 4.0)),)
    assert page.failure == "partial_success"


def test_overloaded_text_layers_are_rasterized_before_parsing(monkeypatch: pytest.MonkeyPatch, pdf: Path) -> None:
    converter = Converter([], [])
    seen: list[Path] = []
    original = converter.convert
    monkeypatch.setattr(
        converter, "convert", lambda source, **kwargs: seen.append(source) or original(source, **kwargs)
    )
    monkeypatch.setattr(document, "text_layer_overloaded", lambda page: True)

    list(reader_with(monkeypatch, converter).read(pdf))

    assert seen[0] != pdf
    assert seen[0].name == pdf.name

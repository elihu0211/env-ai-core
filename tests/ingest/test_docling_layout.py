"""一段頁的版面整理。Docling 物件與 converter 是替身，不載入模型。"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    GraniteVisionTableStructureOptions,
    TableFormerMode,
    TableStructureOptions,
)

from rag_ocr_core.ingest.docling_layout import (
    TableStructure,
    _box,
    _page_layouts,
    _under_table,
    build_converter,
    parse_page_range,
)
from rag_ocr_core.ingest.layout import LayoutRegion, LayoutTable
from rag_ocr_core.ingest.ocr import OcrPage


class BBox:
    def __init__(self, left: float, top: float, right: float, bottom: float) -> None:
        self.l, self.t, self.r, self.b = left, top, right, bottom

    def to_top_left_origin(self, page_height: float) -> BBox:
        assert page_height == 200
        return self


class Ref:
    def __init__(self, node: Any) -> None:
        self._node = node

    def resolve(self, doc: Any) -> Any:
        return self._node


class Table:
    parent = None

    def __init__(self) -> None:
        self.prov = [SimpleNamespace(page_no=1, bbox=BBox(1, 2, 30, 40))]
        self.data = SimpleNamespace(
            num_rows=1,
            num_cols=1,
            table_cells=[
                SimpleNamespace(
                    start_row_offset_idx=0,
                    start_col_offset_idx=0,
                    row_span=1,
                    col_span=1,
                    column_header=True,
                    bbox=BBox(1, 2, 10, 12),
                )
            ],
        )

    def caption_text(self, doc: Any) -> str:
        return "表  一\n"


class Header:
    def __init__(self, parent: Ref) -> None:
        self.parent = parent
        self.label = SimpleNamespace(value="section_header")
        self.content_layer = "furniture"
        self.level = 0
        self.prov = [SimpleNamespace(page_no=1, bbox=BBox(5, 6, 7, 8))]


class Text:
    parent = None

    def __init__(self) -> None:
        self.label = SimpleNamespace(value="text")
        self.content_layer = "body"
        self.level = 9
        self.prov = [
            SimpleNamespace(page_no=1, bbox=BBox(0, 0, 1, 1)),
            SimpleNamespace(page_no=2, bbox=BBox(2, 3, 4, 5)),
        ]


class Doc:
    def __init__(self, items: list[Any]) -> None:
        self.pages = {
            1: SimpleNamespace(size=SimpleNamespace(width=100.0, height=200.0)),
            2: SimpleNamespace(size=SimpleNamespace(width=100.0, height=200.0)),
        }
        self._items = items
        self.layers: set[Any] | None = None

    def iterate_items(self, included_content_layers: set[Any]) -> list[tuple[Any, int]]:
        self.layers = included_content_layers
        return [(item, 0) for item in self._items]


def test_box_uses_top_left_origin() -> None:
    assert _box(BBox(1.5, 2.5, 3.5, 4.5), 200) == (1.5, 2.5, 3.5, 4.5)


def test_under_table_walks_parent_chain() -> None:
    table = Table()
    assert _under_table(Header(Ref(table)), doc=None, table_type=Table)
    assert not _under_table(Text(), doc=None, table_type=Table)


def test_page_layouts_keeps_boxes_caption_and_header_level() -> None:
    table = Table()
    skipped = SimpleNamespace(prov=[])
    doc = Doc([skipped, table, Header(Ref(table)), Text()])
    ocr = OcrPage((10, 10), ("列",), (0.9,), ((),), (((0.0, 0.0), (1.0, 1.0)),))
    pages = _page_layouts(
        doc,
        1,
        3,
        {1: (ocr, (3.0, 3.0))},
        table_type=Table,
        header_type=Header,
        furniture_layer="furniture",
        content_layers={"body", "furniture"},
    )
    assert doc.layers == {"body", "furniture"}
    assert [page.page_no for page in pages] == [1, 2, 3]
    assert pages[2].size == (0.0, 0.0)
    assert pages[2].items == ()
    assert pages[0].size == (100.0, 200.0)
    assert pages[0].ocr is ocr
    assert pages[0].ocr_scale == (3.0, 3.0)
    laid_table = pages[0].items[0]
    assert isinstance(laid_table, LayoutTable)
    assert laid_table.caption == "表 一"
    assert laid_table.bbox == (1.0, 2.0, 30.0, 40.0)
    assert laid_table.cells[0].column_header is True
    assert laid_table.cells[0].bbox == (1.0, 2.0, 10.0, 12.0)
    header = pages[0].items[1]
    assert isinstance(header, LayoutRegion)
    assert header.furniture is True
    assert header.in_table is True
    assert header.level == 1
    body = pages[0].items[2]
    assert isinstance(body, LayoutRegion)
    assert body.label == "text"
    assert body.level == 1
    assert body.in_table is False
    assert pages[1].items[0].bbox == (2.0, 3.0, 4.0, 5.0)


class Engine:
    def recognize(self, image_bgr: Any) -> OcrPage:
        raise AssertionError(image_bgr)


class Options:
    _job = None


def test_parse_page_range_limits_ocr_pages_to_the_range() -> None:
    class Converter:
        def __init__(self) -> None:
            self.format_to_options = {
                InputFormat.PDF: SimpleNamespace(pipeline_options=SimpleNamespace(ocr_options=Options()))
            }
            self.seen: tuple[Any, ...] = ()

        def convert(self, pdf_path: Path, page_range: tuple[int, int], raises_on_error: bool) -> Any:
            job = self.format_to_options[InputFormat.PDF].pipeline_options.ocr_options._job
            self.seen = (pdf_path, page_range, raises_on_error, job.ocr_pages, job.engine)
            return SimpleNamespace(document=Doc([]))

    converter = Converter()
    engine = Engine()
    pdf = Path("scan.pdf")
    pages = parse_page_range(converter, pdf, 2, 3, frozenset({1, 2, 9}), ocr_engine=engine)
    assert converter.seen == (pdf, (2, 3), True, frozenset({2}), engine)
    assert [page.page_no for page in pages] == [2, 3]
    assert pages[0].size == (100.0, 200.0)
    assert pages[0].ocr is None


def test_build_converter_uses_the_high_table_structure() -> None:
    converter = build_converter(threads=2)
    options = converter.format_to_options[InputFormat.PDF].pipeline_options
    assert options.allow_external_plugins is True
    assert options.ocr_options.kind == "rag_ocr"
    assert isinstance(options.table_structure_options, GraniteVisionTableStructureOptions)
    assert options.accelerator_options.num_threads == 2
    assert options.generate_page_images is False


def test_build_converter_can_select_tableformer() -> None:
    options = build_converter(table=TableStructure.ACCURATE).format_to_options[InputFormat.PDF].pipeline_options
    assert isinstance(options.table_structure_options, TableStructureOptions)
    assert options.table_structure_options.mode is TableFormerMode.ACCURATE
    assert options.table_structure_options.do_cell_matching is True

"""整份 PDF 逐頁讀出：掃描頁辨字、其餘取文字層，並列出要人工覆核的地方。

Docling 做版面分析與表格結構，辨字走 `docling_ocr` 外掛。需要 ``docling`` extra；版面與表格模型要呼叫端另裝完整的
``docling``。沒裝 Docling 也能 import，第一次建 `DocumentReader` 才載入。

    reader = DocumentReader()
    for page in reader.read(Path("scan.pdf")):
        print(page.markdown, page.low_confidence, page.unread)
"""

import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium

from rag_ocr_core.ingest.docling_layout import TableStructure, table_structure_options
from rag_ocr_core.ingest.docling_ocr import OCR_SCALE, OcrJob, ocr_job, ocr_options
from rag_ocr_core.ingest.ocr import OcrEngine, RapidOcrConfig, create_ocr_engine
from rag_ocr_core.pdf.rasterize import rasterize_pages
from rag_ocr_core.pdf.text_layer import page_has_usable_text, text_layer_overloaded


@dataclass(frozen=True, slots=True)
class LowConfidenceLine:
    """辨字信心不到門檻的一行。"""

    text: str
    score: float


@dataclass(frozen=True, slots=True)
class UnreadRegion:
    """版面分析框出、卻沒有任何字的區塊。"""

    label: str
    """Docling 的區塊類別，如 ``text``、``table``、``picture``。"""
    box: tuple[float, float, float, float]
    """（左, 上, 右, 下），單位 pt、左上原點。"""


@dataclass(frozen=True, slots=True)
class PageReading:
    """一頁的讀取結果。"""

    number: int
    """1 起算。"""
    scanned: bool
    """True 是這一頁走辨字，False 是直接取文字層。"""
    markdown: str
    lines: tuple[str, ...]
    """頁上每個文字格的字；整頁沒讀到字時是空的。"""
    low_confidence: tuple[LowConfidenceLine, ...]
    unread: tuple[UnreadRegion, ...]
    failure: str | None
    """沒有完整轉完時是 Docling 的狀態值，其餘欄位只有部分內容。"""

    @property
    def text(self) -> str:
        return "".join(self.lines)


def _build_converter(table: TableStructure = TableStructure.ACCURATE) -> Any:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import LayoutObjectDetectionOptions, PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        generate_parsed_pages=True,  # 保留每行的信心分數
        # 沒讀到字的版面區塊要留著，才列得出漏讀
        layout_options=LayoutObjectDetectionOptions(keep_empty_clusters=True),
        # 辨整頁而不是只辨版面框內，框外的行才不會漏
        allow_external_plugins=True,
        ocr_options=ocr_options(),
        do_table_structure=True,
        table_structure_options=table_structure_options(table),
    )
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def _live_ocr_options(converter: Any) -> Any:
    """`ocr_job` 要掛在 converter 實際持有的那份 ``OcrOptions`` 上。"""
    from docling.datamodel.base_models import InputFormat

    return converter.format_to_options[InputFormat.PDF].pipeline_options.ocr_options


def _unread_regions(regions: Sequence[Any]) -> tuple[UnreadRegion, ...]:
    """版面模型偶爾在同一處多框一次，已有字的區塊蓋住過半就不算漏讀；圖片區塊一律列出。"""

    def covered(region: Any) -> bool:
        return any(other.cells and region.bbox.intersection_over_self(other.bbox) > 0.5 for other in regions)

    return tuple(
        UnreadRegion(region.label.value, region.bbox.as_tuple())
        for region in regions
        if not region.cells and (region.label.value == "picture" or not covered(region))
    )


def _page_reading(result: Any, number: int, *, scanned: bool, min_score: float) -> PageReading:
    """把只轉一頁的 Docling ``ConversionResult`` 整理成 `PageReading`。"""
    cells = [cell for page in result.pages for cell in page.cells]
    regions = [r for page in result.pages if page.predictions.layout for r in page.predictions.layout.clusters]
    status = result.status.value
    return PageReading(
        number=number,
        scanned=scanned,
        markdown=result.document.export_to_markdown(),
        lines=tuple(cell.text for cell in cells),
        low_confidence=tuple(
            LowConfidenceLine(cell.text, cell.confidence)
            for cell in cells
            if cell.from_ocr and cell.confidence < min_score
        ),
        unread=_unread_regions(regions),
        failure=None if status == "success" else status,
    )


def _inspect(source: Path, pages: Iterable[int] | None) -> tuple[list[int], frozenset[int], frozenset[int]]:
    """（要讀的頁, 其中要辨字的頁, 其中文字層超量的頁），頁碼 1 起算。"""
    document = pdfium.PdfDocument(source)
    try:
        everything = range(1, len(document) + 1)
        numbers = [n for n in (everything if pages is None else pages) if n in everything]
        scanned, overloaded = set[int](), set[int]()
        for number in numbers:
            page = document[number - 1]
            if not page_has_usable_text(page):
                scanned.add(number)
            if text_layer_overloaded(page):
                overloaded.add(number)
            page.close()
    finally:
        document.close()
    return numbers, frozenset(scanned), frozenset(overloaded)


class DocumentReader:
    """載一次模型，讀多份檔。辨字引擎共用推論 session，不可並行呼叫。"""

    def __init__(
        self,
        *,
        engine: OcrEngine | None = None,
        min_score: float = 0.8,
        table: TableStructure = TableStructure.ACCURATE,
    ) -> None:
        """*min_score* 以下的辨字行列入 `PageReading.low_confidence`。

        預設引擎連低分的非漢字行也保留：丟掉就沒有人能覆核它。表格預設 TableFormer accurate。
        """
        self._engine = engine or create_ocr_engine("rapidocr", config=RapidOcrConfig(non_han_min_score=0.0))
        self._min_score = min_score
        self._converter = _build_converter(table)

    def read(self, source: Path, pages: Iterable[int] | None = None) -> Iterator[PageReading]:
        """逐頁讀 *source*，讀完一頁交一頁。*pages* 是 1 起算的頁碼，超出範圍的略過；None 是整份。"""
        numbers, scanned, overloaded = _inspect(source, pages)
        with tempfile.TemporaryDirectory() as workspace:
            if overloaded:  # 版面解析吃不下超量的文字層，先換成點陣頁
                rasterized = Path(workspace) / source.name
                rasterize_pages(source, rasterized, overloaded, scale=OCR_SCALE)
                source = rasterized
            for number in numbers:
                yield self._read_page(source, number, scanned=number in scanned)

    def _read_page(self, source: Path, number: int, *, scanned: bool) -> PageReading:
        job = OcrJob(engine=self._engine, ocr_pages=frozenset({number} if scanned else ()))
        with ocr_job(_live_ocr_options(self._converter), job):
            result = self._converter.convert(source, page_range=(number, number), raises_on_error=False)
        return _page_reading(result, number, scanned=scanned, min_score=self._min_score)

"""Docling 的 OCR 外掛：以本函式庫的辨字引擎取代內建 OCR（官方的 ``docling`` entry point 與 ``BaseOcrModel``）。

用法：``PdfPipelineOptions`` 設 ``allow_external_plugins=True``、``ocr_options=ocr_options()``，轉換時以 `ocr_job`
指定引擎與要辨字的頁（可依 `rag_ocr_core.pdf.text_layer` 判斷）。指定頁整頁送辨字，其他頁的 PDF 文字格原樣保留。
辨字結果一份交給 Docling 當文字格，一份原樣留在 ``OcrJob.results``。

- ``OcrOptions.mode`` 不能設 ``FULL_PAGE``：該模式下 Docling 整份文件都不取 PDF 文字格（docling#4058），文字層頁
  的內容幾乎全丟。所以用預設值，由本外掛逐頁決定，辨字頁先清掉 PDF 文字格。
- 任務掛在 ``OcrOptions._job``：OCR 模型在另一條執行緒跑，``ContextVar`` 傳不過去。不持有全域引擎。
- 需要 ``docling`` extra；沒裝 Docling 也能 import，外掛類別第一次取用才定義。
"""

import contextlib
import functools
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from rag_ocr_core.ingest.ocr import OcrEngine, OcrPage

OCR_SCALE = 3
"""渲染倍率（216 dpi），即 zoom 3。"""
OCR_KIND = "rag_ocr"


@dataclass
class OcrJob:
    """一次 convert 的辨字指示與結果。"""

    engine: OcrEngine
    ocr_pages: frozenset[int] | None = None
    """要辨字的頁（1 起算）；None 是每一頁都辨。"""
    results: dict[int, tuple[OcrPage, tuple[float, float]]] = field(default_factory=dict)
    """頁碼 → (辨字結果, 影像每 pt 幾個像素 (x, y))。"""


def _wants_ocr(job: OcrJob, page_no: int) -> bool:
    """*page_no* 是 Docling 的 ``Page.page_no``，1 起算。"""
    return job.ocr_pages is None or page_no in job.ocr_pages


@contextlib.contextmanager
def ocr_job(options: Any, job: OcrJob) -> Iterator[OcrJob]:
    """在這段期間把 *job* 掛到 ``OcrOptions`` 上，不可巢狀。

    *options* 要取 converter 實際持有的那一個：
    ``converter.format_to_options[InputFormat.PDF].pipeline_options.ocr_options``。
    """
    if getattr(options, "_job", None) is not None:
        raise RuntimeError("nested ocr_job")
    options._job = job  # noqa: SLF001
    try:
        yield job
    finally:
        options._job = None  # noqa: SLF001


def _text_cells(result: OcrPage, scale: tuple[float, float]) -> list[Any]:
    from docling_core.types.doc.base import BoundingBox, CoordOrigin
    from docling_core.types.doc.page import BoundingRectangle, TextCell

    cells = []
    for index, (text, score, quad) in enumerate(zip(result.texts, result.scores, result.line_boxes, strict=True)):
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        box = BoundingBox.from_tuple(
            coord=(min(xs) / scale[0], min(ys) / scale[1], max(xs) / scale[0], max(ys) / scale[1]),
            origin=CoordOrigin.TOPLEFT,
        )
        cells.append(
            TextCell(
                index=index,
                text=text,
                orig=text,
                confidence=score,
                from_ocr=True,
                rect=BoundingRectangle.from_bounding_box(box),
            )
        )
    return cells


def _drop_text_layer(page: Any) -> None:
    """清掉 Docling 取到的 PDF 文字格；辨字頁的文字層不能用。"""
    parsed = page.parsed_page
    if parsed is None:
        return
    parsed.textline_cells = []
    parsed.word_cells = []
    parsed.char_cells = []
    parsed.has_lines = parsed.has_words = parsed.has_chars = False


@functools.cache
def _plugin_classes() -> tuple[type, type]:
    """（OcrOptions 子類別, BaseOcrModel 子類別）。"""
    from typing import ClassVar

    import numpy
    from docling.datamodel.pipeline_options import OcrOptions
    from docling.models.base_ocr_model import BaseOcrModel
    from docling.utils.ocr_language import OcrLanguageSupport
    from docling.utils.profiling import TimeRecorder
    from pydantic import Field, PrivateAttr

    class RagOcrOptions(OcrOptions):
        kind: ClassVar[str] = OCR_KIND
        canonicalize_lang: ClassVar[bool] = False
        lang: list[str] = Field(default_factory=list)
        # mode 保持預設：FULL_PAGE 會讓 Docling 整份文件都不取 PDF 文字格（見模組說明）
        scale: float = OCR_SCALE
        _job: Any = PrivateAttr(default=None)

    class RagOcrModel(BaseOcrModel):
        multiple_languages: ClassVar[bool] = False

        def supported_ocr_languages(self) -> OcrLanguageSupport:
            return OcrLanguageSupport(bcp47=["zh-Hant"], native=[])

        def __call__(self, conv_res: Any, page_batch: Any) -> Any:
            job: OcrJob | None = getattr(self.options, "_job", None)
            for page in page_batch:
                page_no = page.page_no
                backend = page._backend  # noqa: SLF001 - Docling 沒有公開的取頁介面
                if not (self.enabled and job and _wants_ocr(job, page_no) and backend and backend.is_valid()):
                    yield page
                    continue
                with TimeRecorder(conv_res, "ocr"):
                    image = backend.get_page_image(scale=self.options.scale)
                    rgb = numpy.asarray(image.convert("RGB"))
                    result = job.engine.recognize(rgb[:, :, ::-1].copy())
                    size = page.size
                    scale = (
                        (result.image_size[0] / size.width, result.image_size[1] / size.height)
                        if size
                        else (self.options.scale, self.options.scale)
                    )
                    job.results[page_no] = (result, scale)
                    _drop_text_layer(page)
                    self.post_process_cells(_text_cells(result, scale), page, conv_res)
                yield page

        @classmethod
        def get_options_type(cls) -> type[OcrOptions]:
            return RagOcrOptions

    return RagOcrOptions, RagOcrModel


def ocr_options() -> Any:
    """本外掛的 ``OcrOptions`` 實例。"""
    return _plugin_classes()[0]()


def ocr_engines() -> dict[str, list[type]]:
    """``[project.entry-points.docling]`` 的進入點。"""
    return {"ocr_engines": [_plugin_classes()[1]]}

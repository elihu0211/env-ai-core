"""Docling 的 OCR 外掛：用本函式庫的辨字引擎取代 Docling 內建 OCR。

走官方介面：entry point 群組 ``docling``、``BaseOcrModel``。

用法：``PdfPipelineOptions`` 設 ``allow_external_plugins=True``、``ocr_options=ocr_options()``，
轉換時用 ``ocr_job`` 指定引擎與要辨字的頁（哪些頁的文字層不能用，可依 ``rag_ocr_core.pdf.text_layer`` 判斷）。
指定的頁整頁送辨字；其他頁的 PDF 文字格原樣保留。辨字結果一份交給 Docling 當文字格（版面分群、表格格子比對要用），
一份原樣留在 ``OcrJob.results`` 供呼叫端使用。

``OcrOptions.mode`` 不能設 ``FULL_PAGE``：Docling 2.146 起在這個模式下整份文件都不取 PDF 文字格（docling#4058），
文字層頁就沒有格子可分群，版面區塊幾乎全被丟掉。所以 mode 用預設值，改由本外掛逐頁決定：
辨字頁先清掉 PDF 文字格再交辨字格（等同 ``FULL_PAGE`` 對那一頁的處理）。

任務掛在這次 convert 的 ``OcrOptions._job``。OCR 模型在另一條執行緒跑，``ContextVar`` 過不去。
不持有全域引擎單例。需要 ``docling`` extra；外掛類別在第一次取用時才定義（``plugin_classes``），
沒裝 Docling 也能 import 本模組。
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from rag_ocr_core.ingest.ocr import OcrEngine, OcrPage

OCR_SCALE = 3
"""渲染倍率（216 dpi），即 zoom 3。"""
OCR_KIND = "envai_ocr"


@dataclass
class OcrJob:
    """一次 convert 的辨字指示、注入的辨字引擎與結果。"""

    engine: OcrEngine
    ocr_pages: frozenset[int] | None = None
    """要辨字的頁（1 起算）；None 是每一頁都辨。"""
    results: dict[int, tuple[OcrPage, tuple[float, float]]] = field(default_factory=dict)
    """頁碼 → (辨字結果, 影像每 pt 幾個像素 (x, y))。"""


def ocr_wanted(job: OcrJob | None, docling_page_no: int) -> bool:
    """這一頁要不要辨字。Docling 的 ``Page.page_no`` 是 **1 起算**（與 ``page_range`` 同一套）。"""
    return job is not None and (job.ocr_pages is None or docling_page_no in job.ocr_pages)


@contextlib.contextmanager
def ocr_job(options: Any, job: OcrJob) -> Iterator[OcrJob]:
    """把 *job* 掛到這次 convert 的 ``OcrOptions`` 上。禁止巢狀。

    ``options`` 要取 converter 實際持有的那一個：
    ``converter.format_to_options[InputFormat.PDF].pipeline_options.ocr_options``。
    """
    if getattr(options, "_job", None) is not None:
        raise RuntimeError("nested ocr_job")
    options._job = job
    try:
        yield job
    finally:
        options._job = None


def _text_cells(result: OcrPage, scale: tuple[float, float]) -> list[Any]:
    from docling_core.types.doc import BoundingBox, CoordOrigin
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
    """辨字頁的文字層不能用：清掉 Docling 取到的 PDF 文字格，之後只留辨字格。"""
    parsed = page.parsed_page
    if parsed is None:
        return
    parsed.textline_cells = []
    parsed.word_cells = []
    parsed.char_cells = []
    parsed.has_lines = parsed.has_words = parsed.has_chars = False


@functools.cache
def plugin_classes() -> tuple[type, type]:
    """(OcrOptions 子類別, BaseOcrModel 子類別)；第一次呼叫時 import Docling 並定義。"""
    from typing import ClassVar

    import numpy
    from docling.datamodel.pipeline_options import OcrOptions
    from docling.models.base_ocr_model import BaseOcrModel
    from docling.utils.ocr_language import OcrLanguageSupport
    from docling.utils.profiling import TimeRecorder
    from pydantic import Field, PrivateAttr

    class EnvaiOcrOptions(OcrOptions):
        kind: ClassVar[str] = OCR_KIND
        canonicalize_lang: ClassVar[bool] = False
        lang: list[str] = Field(default_factory=list)
        # mode 保持預設：FULL_PAGE 會讓 Docling 整份文件都不取 PDF 文字格（見模組說明）
        scale: float = OCR_SCALE
        _job: Any = PrivateAttr(default=None)

    class EnvaiOcrModel(BaseOcrModel):
        multiple_languages: ClassVar[bool] = False

        def supported_ocr_languages(self) -> OcrLanguageSupport:
            return OcrLanguageSupport(bcp47=["zh-Hant"], native=[])

        def __call__(self, conv_res: Any, page_batch: Any) -> Any:
            job = self.options._job
            for page in page_batch:
                page_no = page.page_no  # 1 起算，見 ocr_wanted
                backend = page._backend
                if not self.enabled or not ocr_wanted(job, page_no) or backend is None or not backend.is_valid():
                    yield page
                    continue
                with TimeRecorder(conv_res, "ocr"):
                    image = backend.get_page_image(scale=self.options.scale)
                    rgb = numpy.asarray(image.convert("RGB"))
                    assert job is not None  # ocr_wanted 已確認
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
            return EnvaiOcrOptions

    return EnvaiOcrOptions, EnvaiOcrModel


def ocr_options() -> Any:
    """本外掛的 Docling ``OcrOptions`` 實例（216 dpi）。"""
    return plugin_classes()[0]()


def ocr_engines() -> dict[str, list[type]]:
    """Docling 外掛工廠的進入點（本套件的 ``[project.entry-points.docling]``）。"""
    return {"ocr_engines": [plugin_classes()[1]]}

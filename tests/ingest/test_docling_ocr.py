"""Docling OCR 外掛。用真的 Docling 外掛類別，頁面與辨字引擎是替身，不載入模型。"""

import threading
from types import SimpleNamespace
from typing import Any

import pytest
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.pipeline_options import OcrMode
from docling.models.factories import get_ocr_factory
from PIL import Image

from rag_ocr_core.ingest.docling_ocr import OCR_KIND, OcrJob, ocr_job, ocr_options, ocr_wanted
from rag_ocr_core.ingest.ocr import OcrPage

QUAD = ((30.0, 60.0), (150.0, 60.0), (150.0, 90.0), (30.0, 90.0))


class Engine:
    def __init__(self) -> None:
        self.images: list[Any] = []

    def recognize(self, image_bgr: Any) -> OcrPage:
        self.images.append(image_bgr)
        return OcrPage((image_bgr.shape[1], image_bgr.shape[0]), ("合成",), (0.9,), ((),), (QUAD,))


class Backend:
    """100×200 pt 的紅色頁面。"""

    def get_page_image(self, scale: float) -> Image.Image:
        return Image.new("RGB", (int(100 * scale), int(200 * scale)), (255, 0, 0))

    def is_valid(self) -> bool:
        return True


def fake_page(page_no: int) -> SimpleNamespace:
    parsed = SimpleNamespace(
        textline_cells=["pdf"],
        word_cells=["pdf"],
        char_cells=["pdf"],
        has_lines=True,
        has_words=True,
        has_chars=True,
    )
    size = SimpleNamespace(width=100, height=200)
    return SimpleNamespace(page_no=page_no, _backend=Backend(), size=size, parsed_page=parsed)


def build_model() -> tuple[Any, list[tuple[int, list[Any]]]]:
    """經 Docling 自己的外掛工廠建模型；回傳（模型, 收到的 (頁碼, 辨字格)）。"""
    factory = get_ocr_factory(allow_external_plugins=True)
    model = factory.create_instance(
        options=ocr_options(), enabled=True, artifacts_path=None, accelerator_options=AcceleratorOptions()
    )
    received: list[tuple[int, list[Any]]] = []
    model.post_process_cells = lambda cells, page, conv_res: received.append((page.page_no, cells))
    return model, received


def run(model: Any, pages: list[SimpleNamespace]) -> list[SimpleNamespace]:
    return list(model(SimpleNamespace(timings={}), pages))


def test_docling_finds_the_plugin_through_the_entry_point() -> None:
    assert OCR_KIND in get_ocr_factory(allow_external_plugins=True).registered_kind


def test_options_do_not_use_full_page_mode() -> None:
    assert ocr_options().mode != OcrMode.FULL_PAGE


def test_only_wanted_pages_are_recognized_and_lose_their_pdf_cells() -> None:
    model, received = build_model()
    engine = Engine()
    pages = [fake_page(1), fake_page(2)]

    with ocr_job(model.options, OcrJob(engine=engine, ocr_pages=frozenset({2}))) as job:
        assert run(model, pages) == pages

    assert list(job.results) == [2]
    assert job.results[2][1] == (3.0, 3.0)
    assert (pages[0].parsed_page.textline_cells, pages[0].parsed_page.has_chars) == (["pdf"], True)
    assert (pages[1].parsed_page.textline_cells, pages[1].parsed_page.has_chars) == ([], False)
    assert engine.images[0][0, 0].tolist() == [0, 0, 255]  # 引擎收 BGR
    ((page_no, (cell,)),) = received
    box = cell.rect.to_bounding_box()
    assert (page_no, cell.text, cell.from_ocr) == (2, "合成", True)
    assert (box.l, box.t, box.r, box.b) == pytest.approx((10, 20, 50, 30))


def test_job_without_page_list_recognizes_every_page() -> None:
    model, _ = build_model()

    with ocr_job(model.options, OcrJob(engine=Engine())) as job:
        run(model, [fake_page(1), fake_page(2)])

    assert list(job.results) == [1, 2]


def test_model_on_another_thread_still_sees_the_job() -> None:
    model, _ = build_model()

    with ocr_job(model.options, OcrJob(engine=Engine())) as job:
        thread = threading.Thread(target=run, args=(model, [fake_page(1)]))
        thread.start()
        thread.join()

    assert list(job.results) == [1]


def test_without_a_job_pages_pass_through() -> None:
    model, received = build_model()
    page = fake_page(1)

    assert run(model, [page]) == [page]
    assert (received, page.parsed_page.textline_cells) == ([], ["pdf"])


def test_ocr_wanted_uses_one_based_page_numbers() -> None:
    job = OcrJob(engine=Engine(), ocr_pages=frozenset({1, 3}))

    assert [ocr_wanted(job, n) for n in (1, 2, 3)] == [True, False, True]
    assert not ocr_wanted(None, 1)


def test_ocr_job_rejects_nesting_and_clears_the_slot() -> None:
    options = ocr_options()
    job = OcrJob(engine=Engine())

    with ocr_job(options, job), pytest.raises(RuntimeError, match="nested ocr_job"), ocr_job(options, job):
        pass
    assert options._job is None

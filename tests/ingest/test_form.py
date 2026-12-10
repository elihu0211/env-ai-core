"""固定版面表單的逐格辨識。影像是合成圖形，辨字用替身，不載入模型。"""

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from rag_ocr_core.ingest.form import AlignmentError, Cell, _read_cell, cell_engine, read_cells, render_pages
from rag_ocr_core.ingest.ocr import OcrPage, RapidOcrEngine

AREA = Cell("area", 1, (100, 600, 340, 660))


def line_box(left: float, top: float) -> tuple[tuple[float, float], ...]:
    return ((left, top), (left + 40, top), (left + 40, top + 20), (left, top + 20))


class Engine:
    """lines 是 (文字, 信心, 左, 上)；記下收到的影像。"""

    def __init__(self, *lines: tuple[str, float, float, float]) -> None:
        self.lines = lines
        self.images: list[Any] = []

    def recognize(self, image_bgr: Any) -> OcrPage:
        self.images.append(image_bgr)
        return OcrPage(
            (image_bgr.shape[1], image_bgr.shape[0]),
            tuple(line[0] for line in self.lines),
            tuple(line[1] for line in self.lines),
            tuple(() for _ in self.lines),
            tuple(line_box(line[2], line[3]) for line in self.lines),
        )


def blank_page(seed: int) -> Any:
    random = np.random.default_rng(seed)
    image = np.full((800, 600, 3), 255, np.uint8)
    for _ in range(220):
        x, y = int(random.integers(10, 560)), int(random.integers(10, 560))
        cv2.putText(image, chr(int(random.integers(65, 91))), (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    return image


def filled_and_scanned(blank: Any) -> tuple[Any, Any]:
    """在 AREA 那格塗一塊黑，再整張歪斜位移，回傳（掃描頁, 空白表座標到掃描頁的轉換）。"""
    filled = blank.copy()
    cv2.rectangle(filled, (180, 615), (260, 645), (0, 0, 0), -1)
    matrix = cv2.getRotationMatrix2D((300, 400), 3, 1.0)
    matrix[:, 2] += (12, -9)
    return cv2.warpAffine(filled, matrix, (600, 800), borderValue=(255, 255, 255)), matrix


def test_skewed_page_is_cropped_at_the_assigned_cell() -> None:
    blank = blank_page(1)
    scan, matrix = filled_and_scanned(blank)
    engine = Engine(("600", 0.95, 0, 0))

    (result,) = read_cells([scan], [blank], [AREA], engine=engine)

    sent = engine.images[0]
    assert sent.shape[:2] == (736, 736)
    top, left = (736 - 60) // 2, (736 - 240) // 2  # 240×60 的格子置中
    assert sent[top + 30, left + 120].mean() < 80  # 塗黑處回到格子中央
    assert sent[top + 30, left + 20].mean() > 200
    assert (result.cell, result.text, result.score) == (AREA, "600", 0.95)
    assert result.quad[0] == pytest.approx(tuple(matrix @ (100, 600, 1)), abs=3)


def test_cell_larger_than_the_canvas_keeps_a_margin() -> None:
    engine = Engine()

    _read_cell(engine, np.zeros((800, 900, 3), np.uint8))

    assert engine.images[0].shape[:2] == (832, 932)


def test_lines_in_one_cell_follow_reading_order_and_keep_the_lowest_score() -> None:
    engine = Engine(("右", 0.9, 60, 2), ("下一行", 0.7, 0, 40), ("左", 0.99, 0, 0))

    assert _read_cell(engine, blank_page(1)[:60, :200]) == ("左 右 下一行", 0.7)


def test_empty_cell_has_no_text_but_keeps_its_place() -> None:
    blank = blank_page(1)

    (result,) = read_cells([blank], [blank], [AREA], engine=Engine())

    assert (result.text, result.score) == (None, None)
    assert result.quad[0] == pytest.approx((100, 600), abs=1)


def test_results_follow_the_order_of_cells_across_pages() -> None:
    blanks = [blank_page(1), blank_page(2)]
    cells = [Cell("b", 2, (0, 0, 100, 40)), Cell("a", 1, (0, 0, 100, 40))]

    results = read_cells(blanks, blanks, cells, engine=Engine())

    assert [result.cell.name for result in results] == ["b", "a"]


def test_a_different_page_is_rejected() -> None:
    with pytest.raises(AlignmentError):
        read_cells([blank_page(2)], [blank_page(1)], [AREA], engine=Engine())


def test_a_blank_scan_is_rejected() -> None:
    with pytest.raises(AlignmentError):
        read_cells([np.full((800, 600, 3), 255, np.uint8)], [blank_page(1)], [AREA], engine=Engine())


def test_page_count_must_match() -> None:
    with pytest.raises(AlignmentError):
        read_cells([], [blank_page(1)], [AREA], engine=Engine())


@pytest.mark.parametrize(("page", "box"), [(1, (-5, 0, 100, 40)), (0, (0, 0, 100, 40))], ids=["框", "頁碼"])
def test_cell_outside_the_blank_form_is_rejected(page: int, box: tuple[int, int, int, int]) -> None:
    blank = blank_page(1)

    with pytest.raises(ValueError, match="超出空白表"):
        read_cells([blank], [blank], [Cell("area", page, box)], engine=Engine())


def test_cell_engine_keeps_low_score_lines() -> None:
    engine = cell_engine(banned_chars="x")

    assert isinstance(engine, RapidOcrEngine)
    assert (engine.config.non_han_min_score, engine.config.banned_chars) == (0.0, "x")
    assert engine.config.det_model == "ppocrv5_mobile"
    assert cell_engine(det_model="ppocrv6_small").config.det_model == "ppocrv6_small"


def test_render_pages_returns_one_bgr_image_per_page(tmp_path: Path) -> None:
    pdf = tmp_path / "red.pdf"
    red = Image.new("RGB", (72, 36), (255, 0, 0))
    red.save(pdf, save_all=True, append_images=[red])  # 72 dpi：頁面 72×36 pt

    pages = render_pages(pdf, dpi=144)

    assert [page.shape for page in pages] == [(72, 144, 3), (72, 144, 3)]
    blue, green, red_channel = pages[0][36, 72].tolist()
    assert (blue < 20, green < 20, red_channel > 235) == (True, True, True)

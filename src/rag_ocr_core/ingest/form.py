"""固定版面表單：掃描頁對齊空白表，逐格裁下辨字。

整頁辨完再分配會把相鄰窄格併成一框，所以一格一格辨。影像是 BGR 陣列（PDF 用 `render_pages` 轉）；每格是什麼欄位、
值怎麼清洗由呼叫端決定。需要 ``form`` extra。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pypdfium2 as pdfium

from rag_ocr_core.ingest.ocr import OcrEngine, RapidOcrConfig, create_ocr_engine

type PixelBox = tuple[int, int, int, int]
"""空白表影像上的（左, 上, 右, 下）像素。"""
type Quad = tuple[tuple[float, float], ...]

#: 相符特徵點少於此數，視為不是同一張表。
_MIN_MATCHES = 30
#: 偵測器的短邊下限（RapidOCR 預設）。矮格子直接送會被放大十幾倍、字被切碎，所以置中墊白到這個大小。
_CANVAS = 736
#: 比 `_CANVAS` 大的格子四周仍留白，貼邊的字才框得到。
_MARGIN = 16


class AlignmentError(Exception):
    """掃描檔對不上空白表。"""


@dataclass(frozen=True, slots=True)
class Cell:
    """表上的一格。"""

    name: str
    page: int
    """1 起算；掃描檔頁序要和空白表相同。"""
    box: PixelBox


@dataclass(frozen=True, slots=True)
class CellText:
    """一格讀到的字；沒讀到時 ``text``、``score`` 是 None。"""

    cell: Cell
    text: str | None
    score: float | None
    """各行信心的最低值。"""
    quad: Quad
    """這一格在掃描頁上的四點框（像素），供覆核時對照原圖。"""


def render_pages(source: Path, *, dpi: int) -> list[Any]:
    """PDF 逐頁渲染成 BGR 影像。掃描檔與空白表要用同一個 *dpi*，`Cell.box` 才對得上。"""
    document = pdfium.PdfDocument(source)
    try:
        # pdfium 的原生位元序就是 BGR；複製一份，影像才不會指向釋放掉的點陣緩衝區
        return [page.render(scale=dpi / 72).to_numpy().copy() for page in document]
    finally:
        document.close()


def cell_engine(**config: Any) -> OcrEngine:
    """單格辨字用的引擎；*config* 傳給 `RapidOcrConfig`，可蓋過下列設定。

    低分行一律保留（丟掉一行，剩下的半截會被當成整格的值）；偵測用 v5 mobile（單格上 v6 small 高信心的錯值較多）。
    """
    settings = {"non_han_min_score": 0.0, "det_model": "ppocrv5_mobile", **config}
    return create_ocr_engine("rapidocr", config=RapidOcrConfig(**settings))


def align(scan: Any, blank: Any) -> tuple[Any, Any]:
    """回傳（對齊空白表的掃描頁, 空白表座標轉回掃描頁的矩陣）。"""
    orb = cv2.ORB.create(12000)
    keys, found = [], []
    for image in (scan, blank):
        points, descriptors = orb.detectAndCompute(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), None)
        keys.append(points)
        found.append(descriptors)
    if any(descriptors is None for descriptors in found):
        raise AlignmentError("頁面沒有可比對的內容")
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(found[0], found[1], k=2)
    good = [pair[0] for pair in pairs if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance]
    matrix = inliers = None
    if len(good) >= _MIN_MATCHES:
        source = np.array([keys[0][match.queryIdx].pt for match in good], dtype=np.float32)
        target = np.array([keys[1][match.trainIdx].pt for match in good], dtype=np.float32)
        matrix, inliers = cv2.findHomography(source, target, cv2.RANSAC, 3.0)
    if matrix is None or inliers is None or int(inliers.sum()) < _MIN_MATCHES:
        raise AlignmentError("對不上空白表，確認頁序與掃描品質")
    height, width = blank.shape[:2]
    aligned = cv2.warpPerspective(scan, matrix, (width, height), borderValue=(255, 255, 255))
    return aligned, np.linalg.inv(matrix)


def _to_scan(box: PixelBox, back: Any) -> Quad:
    """空白表上的框轉成掃描頁上的四點框；*back* 是 `align` 回傳的矩陣。"""
    left, top, right, bottom = box
    corners = np.array([[(left, top), (right, top), (right, bottom), (left, bottom)]], dtype=np.float32)
    return tuple((float(x), float(y)) for x, y in cv2.perspectiveTransform(corners, back)[0])


def _read_cell(engine: OcrEngine, image: Any) -> tuple[str | None, float | None]:
    """一格的字與最低行信心；多行依閱讀順序以空格相接。"""
    tall, wide = (max(_CANVAS - size, 2 * _MARGIN) for size in image.shape[:2])
    borders = (tall // 2, tall - tall // 2, wide // 2, wide - wide // 2)
    page = engine.recognize(cv2.copyMakeBorder(image, *borders, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
    if not page.texts:
        return None, None
    rows: list[list[tuple[float, float, float, str]]] = []  # 每行是（中心高度, 左緣, 行高, 文字）
    for box, text in sorted(zip(page.line_boxes, page.texts, strict=True), key=lambda item: sum(y for _, y in item[0])):
        ys = [y for _, y in box]
        line = (sum(ys) / len(ys), min(x for x, _ in box), max(ys) - min(ys), text)
        if rows and line[0] - rows[-1][0][0] <= rows[-1][0][2] / 2:
            rows[-1].append(line)
        else:
            rows.append([line])
    ordered = [line[3] for row in rows for line in sorted(row, key=lambda item: item[1])]
    return " ".join(ordered), min(page.scores)


def read_cells(
    scans: Sequence[Any],
    blanks: Sequence[Any],
    cells: Sequence[Cell],
    *,
    engine: OcrEngine | None = None,
) -> list[CellText]:
    """逐格讀出掃描檔，順序同 *cells*；每頁只對位一次。

    頁數不同或對不上丟 `AlignmentError`，格子超出空白表丟 ``ValueError``。
    不給 *engine* 時用 `cell_engine`，每次呼叫都重新載入模型。
    """
    if len(scans) != len(blanks):
        raise AlignmentError(f"掃描檔要有 {len(blanks)} 頁，現在是 {len(scans)} 頁")
    for cell in cells:
        if not 1 <= cell.page <= len(blanks):
            raise ValueError(f"{cell.name} 的頁碼超出空白表：{cell.page}")
        left, top, right, bottom = cell.box
        height, width = blanks[cell.page - 1].shape[:2]
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ValueError(f"{cell.name} 的框超出空白表：{cell.box}")
    engine = engine or cell_engine()
    pages = {number: align(scans[number - 1], blanks[number - 1]) for number in sorted({cell.page for cell in cells})}
    results = []
    for cell in cells:
        aligned, back = pages[cell.page]
        left, top, right, bottom = cell.box
        text, score = _read_cell(engine, aligned[top:bottom, left:right])
        results.append(CellText(cell, text, score, _to_scan(cell.box, back)))
    return results

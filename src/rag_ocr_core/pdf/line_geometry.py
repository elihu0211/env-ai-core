"""文字區塊逐行座標：區塊原文每一行落在 PDF 頁面上的位置，句子由字元區間取矩形。

區塊文字由逐字序列（`rag_ocr_core.pdf.text_geometry.GlyphText`）組成，座標在組區塊的同一刻、從同一份逐字序列記下：
區塊與座標一起建、一起搬、一起丟，不存在「區塊有了、座標還沒算」或兩者對不上的狀態，所以不需要事後對齊、
逐句驗收或回填。座標記到「行」與「行內每個字的左右邊界」，句子怎麼切與座標無關：切句規則改了，已存的座標照樣可用。

- 一行（`LineRun`）＝同一頁、閱讀順序連續、行高相交、縫裡沒有段外字的一串字（`text_geometry.line_groups`）；
  矩形依整頁逐字序列避開段外字。句子只取一行的一部分時，左右邊界取該句頭尾字的字框，上下沿用整行。
- 合成字（表格標頭、格與格之間的空白、跨頁補的標頭）沒有字框，不在任何一行的字裡。
- 座標是 PDF 使用者空間（見 `rag_ocr_core.pdf.text_geometry`）。
- 只依賴純 Python 的 `text_geometry`，不需要 `pdf` extra。座標怎麼序列化、存在哪裡由消費端決定，不在這裡。
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rag_ocr_core.pdf.text_geometry import Box, GlyphText, line_groups, separable_glyphs

__all__ = [
    "ChunkLines",
    "LineRun",
    "PageView",
    "line_runs",
    "region_run",
    "sentence_rects",
    "shift_runs",
]


@dataclass(frozen=True, slots=True)
class LineRun:
    """區塊原文 ``[start, end)`` 在某一頁的一行。"""

    page: int
    """1 起算。"""
    start: int
    end: int
    """區塊原文的字元位置（Python code point），不含 ``end``。"""
    rect: Box
    """整行矩形，PDF 使用者空間。"""
    edges: tuple[tuple[float, float] | None, ...]
    """``start`` 起每個字的（左, 右）邊界；沒有字框或畫不出的字為 None。長度＝``end - start``。"""


type PageView = tuple[float, float]
"""一頁的可見寬高（pt），與 pdf.js `getViewport({ scale: 1 })` 相同。"""
type ChunkLines = tuple[str, tuple[LineRun, ...], Mapping[int, PageView]]
"""（區塊原文, 逐行座標, 頁碼 → 頁面寬高）。沒記下頁面尺寸時，第三項是空的。"""


def line_runs(text: GlyphText, page_text: GlyphText | None = None) -> tuple[LineRun, ...]:
    """*text*（同一頁的一段逐字文字）的逐行座標，位置是在 *text* 裡的位置。

    *page_text*＝*text* 所在那一頁的完整逐字序列（`rag_ocr_core.pdf.glyphs.text_layer_glyphs`／`ocr_glyphs`），
    給了才避得開縫裡與邊緣的段外字。
    """
    by_page: dict[int, list[tuple[int, Any]]] = {}
    for index, glyph in enumerate(text.glyphs):
        if glyph is not None:
            by_page.setdefault(glyph.page, []).append((index, glyph))
    runs: list[LineRun] = []
    for page, located in by_page.items():
        drawn, obstacles = separable_glyphs(located, page_text)
        if not drawn:
            continue
        order = None
        if page_text is not None:
            positions = {id(g): i for i, g in enumerate(page_text.glyphs) if g is not None}
            order = [positions.get(id(glyph), index) for index, glyph in drawn]
        groups = line_groups([glyph for _, glyph in drawn], obstacles, centers=located[0][1].ocr, order=order)
        for members, rect in groups:
            indexes = [drawn[member][0] for member in members]
            start, end = indexes[0], indexes[-1] + 1
            boxes = {drawn[member][0]: drawn[member][1].box for member in members}
            edges = tuple((boxes[i][0], boxes[i][2]) if i in boxes else None for i in range(start, end))
            runs.append(LineRun(page, start, end, rect, edges))
    return tuple(runs)


def region_run(page: int, text: str, box: Box) -> LineRun:
    """整段 *text* 落在同一個使用者空間矩形（圖區）。沒有逐字框：每個字的左右緣都是矩形的左右緣，
    任一句子相交出來都是整塊圖。"""
    left, _, right, _ = box
    return LineRun(page, 0, len(text), box, ((left, right),) * len(text))


def shift_runs(runs: Iterable[LineRun], offset: int) -> tuple[LineRun, ...]:
    """位置整體位移 *offset*（這段文字接在區塊原文的第 *offset* 個字之後）。"""
    return tuple(LineRun(r.page, r.start + offset, r.end + offset, r.rect, r.edges) for r in runs)


def sentence_rects(runs: Sequence[LineRun], start: int, end: int) -> list[tuple[int, tuple[Box, ...]]]:
    """區塊原文 ``[start, end)``（一句）依頁的矩形；頁序依該句第一次出現在哪一頁。沒有任何字框時回空清單。"""
    by_page: dict[int, list[Box]] = {}
    for run in runs:
        lo, hi = max(start, run.start), min(end, run.end)
        if lo >= hi:
            continue
        edges = [edge for edge in run.edges[lo - run.start : hi - run.start] if edge is not None]
        if not edges:
            continue
        if lo == run.start and hi == run.end:
            rect = run.rect
        else:
            left = max(run.rect[0], min(edge[0] for edge in edges))
            right = min(run.rect[2], max(edge[1] for edge in edges))
            rect = (left, run.rect[1], right, run.rect[3])
        by_page.setdefault(run.page, []).append(rect)
    return [(page, tuple(rects)) for page, rects in by_page.items()]

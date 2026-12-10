"""PDF 每頁的逐字序列與字框：文字層頁取 pdfium 的字框，掃描頁換算 RapidOCR 的單字框。

解析流程的切片文字由這裡的字串成（`text_geometry.GlyphText`）：版面元素、表格的每一格各以
`glyphs_in_region` 取框內的字，所以切片裡每個字都帶著它在原檔的位置，句子的反白矩形直接由字框合併，
不必在顯示時拿句子比對 PDF 文字。

- 文字層：pypdfium2 `PdfTextPage` 逐字取 unicode 與緊框（`get_charbox`）。pdfium 的字框本來就在頁面使用者空間，
  不受 crop box 與 ``/Rotate`` 影響（2026-10-29 以四種旋轉、偏移 crop box 實測）。不用 PyMuPDF：AGPL。
- 掃描頁：RapidOCR ``return_word_box=True, return_single_char_box=True`` 的 ``word_results``（3.10：逐行、每字一個
  四點框，影像像素）。像素先依渲染倍率換成顯示座標（pt、左上原點、已套旋轉），再由 `PageFrame` 換回使用者空間。
- 表格：Docling 給每一格的框；對該格的框做 `glyphs_in_region`，數字引用就只標到那一格。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from rag_ocr_core.pdf.text_geometry import Box, Glyph, GlyphText

__all__ = [
    "OcrWord",
    "PageFrame",
    "glyphs_in_region",
    "ocr_glyphs",
    "partition_glyphs",
    "text_layer_glyphs",
]

type OcrWord = tuple[str, float, Sequence[Sequence[float]]]
"""RapidOCR ``word_results`` 的一個元素：(文字, 信心, 四點框 [[x, y] × 4]，影像像素、左上原點)。"""


@dataclass(frozen=True, slots=True)
class PageFrame:
    """頁面的顯示框：``box``＝crop box 與 media box 的交集（使用者空間），``rotation``＝``/Rotate``（0、90、180、270）。

    顯示座標＝pdfium 渲染與 Docling 所用的座標：套用旋轉後、左上原點、pt。
    """

    box: Box
    rotation: int

    @classmethod
    def of(cls, page: pdfium.PdfPage) -> Self:
        return cls(tuple(float(v) for v in page.get_bbox()), page.get_rotation() % 360)  # type: ignore[arg-type]

    @property
    def display_size(self) -> tuple[float, float]:
        width, height = self.box[2] - self.box[0], self.box[3] - self.box[1]
        return (height, width) if self.rotation in (90, 270) else (width, height)

    def to_user(self, u: float, v: float) -> tuple[float, float]:
        """顯示座標 (u 往右, v 往下) → 使用者空間 (x, y)。"""
        x0, y0, x1, y1 = self.box
        match self.rotation:
            case 0:
                return x0 + u, y1 - v
            case 90:
                return x0 + v, y0 + u
            case 180:
                return x1 - u, y0 + v
            case 270:
                return x1 - v, y1 - u
        raise ValueError(f"/Rotate 必須是 90 的倍數：{self.rotation}")

    def to_user_box(self, left: float, top: float, right: float, bottom: float) -> Box:
        """顯示座標的框（左上原點）→ 使用者空間的框。"""
        ax, ay = self.to_user(left, top)
        bx, by = self.to_user(right, bottom)
        return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    def to_display_box(self, box: Box) -> Box:
        """使用者空間的框 → 顯示座標的框 ``(left, top, right, bottom)``（`to_user_box` 的反運算）。"""
        x0, y0, x1, y1 = self.box
        corners = [(box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3])]
        match self.rotation:
            case 0:
                points = [(x - x0, y1 - y) for x, y in corners]
            case 90:
                points = [(y - y0, x - x0) for x, y in corners]
            case 180:
                points = [(x1 - x, y - y0) for x, y in corners]
            case _:
                points = [(y1 - y, x1 - x) for x, y in corners]
        us, vs = [p[0] for p in points], [p[1] for p in points]
        return (min(us), min(vs), max(us), max(vs))


def _charbox(textpage: pdfium.PdfTextPage, index: int, *, loose: bool) -> Box | None:
    """有面積的字框；pdfium 取不到（``PdfiumError``）或零面積時回 None。"""
    try:
        left, bottom, right, top = textpage.get_charbox(index, loose=loose)
    except pdfium.PdfiumError:
        return None
    if right <= left or top <= bottom:
        return None
    return (float(left), float(bottom), float(right), float(top))


#: pdfium 對 BMP 以外的字（CJK 擴充 B 區等）可能逐個回傳 UTF-16 代理對；落單的代理不是合法字元，進不了 Postgres。
_HIGH_SURROGATE = 0xD800
_LOW_SURROGATE = 0xDC00
_SURROGATE_END = 0xE000


def _text_glyph(textpage: pdfium.PdfTextPage, index: int, span: int, char: str, page_no: int) -> Glyph | None:
    """字框：代理對的兩半各有一個框時取聯集。"""
    if char.isspace() or pdfium_c.FPDFText_IsGenerated(textpage.raw, index) == 1:
        return None
    boxes = [box for i in range(index, index + span) if (box := _charbox(textpage, i, loose=False)) is not None]
    if not boxes:
        return None
    loose = [box for i in range(index, index + span) if (box := _charbox(textpage, i, loose=True)) is not None]
    return Glyph(page_no, _union_boxes(boxes), _union_boxes(loose or boxes))


def _union_boxes(boxes: Sequence[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def text_layer_glyphs(page: pdfium.PdfPage, page_no: int) -> GlyphText:
    """這一頁文字層的完整逐字序列。

    pdfium 自己補的空白與換行（``FPDFText_IsGenerated``）、空白字元與零面積的框都沒有字框；unicode 為 0 的字略過。
    """
    textpage = page.get_textpage()
    try:
        chars: list[str] = []
        glyphs: list[Glyph | None] = []
        count = textpage.count_chars()
        index = 0
        while index < count:
            code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index)
            span = 1
            if _HIGH_SURROGATE <= code < _LOW_SURROGATE and index + 1 < count:
                low = pdfium_c.FPDFText_GetUnicode(textpage.raw, index + 1)
                if _LOW_SURROGATE <= low < _SURROGATE_END:
                    code = 0x10000 + ((code - _HIGH_SURROGATE) << 10) + (low - _LOW_SURROGATE)
                    span = 2
            if code:
                char = chr(code) if not _HIGH_SURROGATE <= code < _SURROGATE_END else "\ufffd"
                chars.append(char)
                glyphs.append(_text_glyph(textpage, index, span, char, page_no))
            index += span
        return GlyphText("".join(chars), tuple(glyphs))
    finally:
        textpage.close()


def _word_box(
    frame: PageFrame, quad: Sequence[Sequence[float]], scale: tuple[float, float], origin: tuple[float, float]
) -> Box:
    xs = [float(point[0]) for point in quad]
    ys = [float(point[1]) for point in quad]
    return frame.to_user_box(
        origin[0] + min(xs) / scale[0],
        origin[1] + min(ys) / scale[1],
        origin[0] + max(xs) / scale[0],
        origin[1] + max(ys) / scale[1],
    )


def _ocr_line(
    words: Sequence[OcrWord],
    line_text: str | None,
    *,
    page_no: int,
    frame: PageFrame,
    scale: tuple[float, float],
    origin: tuple[float, float],
) -> GlyphText:
    chars: list[str] = []
    glyphs: list[Glyph | None] = []
    for text, _score, quad in words:
        box = _word_box(frame, quad, scale, origin)
        # 單字框模式下每個元素都是一個字；英數若仍整個字詞回傳，字詞裡每個字共用整個字詞的框。
        for char in text:
            chars.append(char)
            glyphs.append(None if char.isspace() else Glyph(page_no, box, box, ocr=True))
    joined = "".join(chars)
    if line_text is None or "".join(line_text.split()) != "".join(joined.split()):
        return GlyphText(joined, tuple(glyphs))
    # word_results 不含行內空白（「電話：(02)2311-7722 #2671」）；整行文字去空白後與逐字結果相同時，照整行文字補回空白。
    spaced: list[Glyph | None] = []
    cursor = 0
    for char in line_text:
        if char.isspace():
            spaced.append(None)
            continue
        while chars[cursor].isspace():
            cursor += 1
        spaced.append(glyphs[cursor])
        cursor += 1
    return GlyphText(line_text, tuple(spaced))


def ocr_glyphs(
    word_results: Sequence[Sequence[OcrWord]],
    *,
    page_no: int,
    frame: PageFrame,
    scale: tuple[float, float],
    origin: tuple[float, float] = (0.0, 0.0),
    line_texts: Sequence[str] | None = None,
) -> GlyphText:
    """RapidOCR 一次辨字的逐字序列，行與行之間以沒有字框的換行相接。

    *scale*＝影像每 pt 幾個像素（x、y 各一，整頁渲染時是影像寬高除以 `PageFrame.display_size`）；
    *origin*＝影像左上角在顯示座標的位置（只辨頁面一塊區域時用）。
    *line_texts* 給 RapidOCR 的 ``txts``，用來補回行內空白。
    """
    texts = line_texts if line_texts is not None and len(line_texts) == len(word_results) else None
    lines = [
        _ocr_line(words, texts[index] if texts else None, page_no=page_no, frame=frame, scale=scale, origin=origin)
        for index, words in enumerate(word_results)
    ]
    return GlyphText.join("\n", lines)


def _center_in(box: Box, region: Box) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


def glyphs_in_region(text: GlyphText, page_no: int, region: Box) -> GlyphText:
    """*text* 中字框中心落在 *region*（使用者空間）內的字，保持原順序。

    沒有字框的字（空白、換行）只在前後最近的有框字都入選時保留，所以框內的字間空白與換行還在、框外的不會混進來。
    組切片時同一頁有好幾個區塊要用 `partition_glyphs`，免得區塊重疊時同一個字被取兩次。
    """
    owner = [0 if g is not None and g.page == page_no and _center_in(g.box, region) else None for g in text.glyphs]
    return _split_by_owner(text, owner, 1)[0]


def _box_area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def partition_glyphs(text: GlyphText, page_no: int, regions: Sequence[Box]) -> list[GlyphText]:
    """把一頁的字分給 *regions*（使用者空間，例如這一頁所有版面元素與表格的每一格），每個字至多歸一個區塊。

    字中心落在好幾個區塊裡時歸給面積最小的那個（最具體的那一格；同面積取先列的）。Docling 的格子框常互相重疊，
    逐一 `glyphs_in_region` 會讓同一個字進兩格，切片文字就多出一個字，矩形內的字也跟著對不上（實測
    表格的字有 1%～67% 落在不止一格）。每個區塊內的字照頁內順序；框內的空白與換行同 `glyphs_in_region`。
    """
    by_area = sorted(enumerate(regions), key=lambda item: (_box_area(item[1]), item[0]))
    owner: list[int | None] = [None] * len(text.glyphs)
    for index, glyph in enumerate(text.glyphs):
        if glyph is None or glyph.page != page_no:
            continue
        # 判準同 `_center_in`；字×區塊可達百萬次，字中心只算一次、不逐次呼叫函式。
        cx, cy = (glyph.box[0] + glyph.box[2]) / 2, (glyph.box[1] + glyph.box[3]) / 2
        for region_index, (left, bottom, right, top) in by_area:
            if left <= cx <= right and bottom <= cy <= top:
                owner[index] = region_index
                break
    return _split_by_owner(text, owner, len(regions))


def _split_by_owner(text: GlyphText, owner: Sequence[int | None], count: int) -> list[GlyphText]:
    """依 *owner*（每個字歸第幾份，不歸任何一份為 None）一趟分成 *count* 份，各自保持原順序。

    沒有字框的字（空白、換行）只在前後最近的有框字屬於同一份時跟著那一份。區塊數可達數百（表格的每一格），
    所以不能每一份各掃一次整頁。
    """
    picked: list[list[int]] = [[] for _ in range(count)]
    previous: int | None = None
    pending: list[int] = []
    for index, (glyph, part) in enumerate(zip(text.glyphs, owner, strict=True)):
        if glyph is None:
            pending.append(index)
            continue
        if part is not None:
            if part == previous:
                picked[part].extend(pending)
            picked[part].append(index)
        previous = part
        pending = []
    return [GlyphText("".join(text.text[i] for i in p), tuple(text.glyphs[i] for i in p)) for p in picked]

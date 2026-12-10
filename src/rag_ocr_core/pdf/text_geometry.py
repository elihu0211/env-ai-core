"""逐字幾何：帶每個字 PDF 座標的文字，以及把其中一段字依行合併成反白矩形。

引用反白以切片自帶的逐行座標錨定，不在顯示時比對字串。
切片文字直接由逐字序列串成（`GlyphText`），座標在同一刻由消費端記下（逐行座標），任何一段字元範圍都對得到確切的字框。

座標一律是 PDF 頁面使用者空間：pt、原點左下、未套 ``/Rotate``、絕對座標（不相對於 crop box）。
pdfium 的字框本來就在這個座標系，pdf.js 的 ``viewport.convertToViewportPoint`` 也直接吃它；
crop box、旋轉與原點翻轉只在兩端各換算一次（辨字見 `glyphs`，顯示由 pdf.js 負責）。

一行一個矩形，就是這一行字框的聯集，顯示時只換算座標、不再改形狀。兩字之間的空白留在聯集裡：
反白蓋的是整行，不是把每個詞切成方塊。縫裡若有這一段以外的字（表格同列的另一格），那一段空隙另起一個矩形，
避免把別人的字鋪進反白。段外字的緊框與這一行重疊時，只在「收一條邊仍蓋得住整行」時收邊；收不乾淨就留整行聯集，
不對半切到單字。矩形是否框得乾淨以 pdfium ``FPDFText_GetBoundedText``（正面積相交才算在框內）為準。
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Self

__all__ = [
    "Box",
    "Glyph",
    "GlyphText",
    "boxes_intersect",
    "line_groups",
    "line_rects",
    "separable_glyphs",
]

type Box = tuple[float, float, float, float]
"""``(left, bottom, right, top)``，PDF 使用者空間。"""

#: 兩字的行高帶重疊不到較矮那個行高的這個比例，就不算同一行。
_SAME_LINE_OVERLAP = 0.5


@dataclass(frozen=True, slots=True)
class Glyph:
    page: int
    """1 起算。"""
    box: Box
    """緊框：反白矩形由它合併，pdfium 的 ``get_text_bounded`` 也以它判定字在不在框內。"""
    line_box: Box
    """判斷同一行用的框：文字層是字型的完整高度（pdfium loose box），同一行的字等高，「一」「，」這類緊框很扁的字
    不會被誤判成另一行；辨字的單字框本來就是整行高，兩者相同。"""
    ocr: bool = False
    """字框來自辨字（掃描頁）。驗收時文字層頁以 pdfium ``get_text_bounded`` 對照，辨字頁以辨字結果對照。"""


@dataclass(frozen=True, slots=True)
class GlyphText:
    """文字與它每個字的字框；``glyphs[i]`` 對應 ``text[i]``（Python code point）。

    ``None`` 表示這個字沒有字框：空白、換行，以及組切片時加入的合成字（如表格切片的「【表格】…；」）。
    它們不畫反白，也不算進驗收要比對的字。
    """

    text: str
    glyphs: tuple[Glyph | None, ...]

    def __post_init__(self) -> None:
        if len(self.text) != len(self.glyphs):
            raise ValueError(f"文字 {len(self.text)} 字，字框 {len(self.glyphs)} 個")

    @classmethod
    def plain(cls, text: str) -> Self:
        """沒有字框的合成文字。"""
        return cls(text, (None,) * len(text))

    def __add__(self, other: GlyphText) -> GlyphText:
        return GlyphText(self.text + other.text, self.glyphs + other.glyphs)

    def __len__(self) -> int:
        return len(self.text)

    def slice(self, start: int, end: int) -> GlyphText:
        return GlyphText(self.text[start:end], self.glyphs[start:end])

    @classmethod
    def join(cls, separator: str, parts: Iterable[GlyphText]) -> GlyphText:
        """以沒有字框的 ``separator`` 串接。"""
        sep = cls.plain(separator)
        text: list[str] = []
        glyphs: list[Glyph | None] = []
        for index, part in enumerate(parts):
            if index:
                text.append(sep.text)
                glyphs.extend(sep.glyphs)
            text.append(part.text)
            glyphs.extend(part.glyphs)
        return cls("".join(text), tuple(glyphs))


def boxes_intersect(a: Box, b: Box) -> bool:
    """正面積相交（pdfium ``GetBoundedText`` 的判準）；只有邊相接不算。"""
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _height(box: Box) -> float:
    return box[3] - box[1]


def _center_x(box: Box) -> float:
    return (box[0] + box[2]) / 2


def _center_y(box: Box) -> float:
    return (box[1] + box[3]) / 2


def _union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _continues_line(band: Box, previous: Box, line_box: Box) -> bool:
    shorter = min(_height(band), _height(line_box))
    if min(band[3], line_box[3]) - max(band[1], line_box[1]) < _SAME_LINE_OVERLAP * shorter:
        return False
    # 往回走＝換行（同一行的字由左往右排；比中心不比左緣，緊排的字框會互相重疊）。
    return _center_x(line_box) >= _center_x(previous)


def _open_gap(previous: Box, nxt: Box) -> Box | None:
    """兩字緊框之間的空隙；重疊或相接（沒有正寬度）就沒有縫。"""
    if nxt[0] - previous[2] <= 0:
        return None
    return (previous[2], min(previous[1], nxt[1]), nxt[0], max(previous[3], nxt[3]))


def _gap_holds_other_glyph(previous: Box, nxt: Box, obstacles: Iterable[Box]) -> bool:
    """縫裡有段外字才分開。空白再寬，中間沒有別人的字，仍是同一行反白。"""
    gap = _open_gap(previous, nxt)
    if gap is None:
        return False
    return any(boxes_intersect(gap, other) for other in obstacles)


def _area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _clip(rect: Box, members: Sequence[Box], obstacles: Iterable[Box], *, min_coverage: float = 0.5) -> Box:
    """把 *rect* 會碰到段外字的邊往內收：每個擋路的字，四個方向各試一次，採段內字留下最多的那一邊
    （*min_coverage*：段內字至少要留在框內的面積比例。收掉鄰行伸進來的一點點可以，把整行壓成一條細線不行）。

    不能只看段外字在左還是在右：句末換行時，下一行行首的字落在這一行矩形的左下角，收左緣會切掉段內的字，該收的是下緣。
    四個方向都會切到段內的字（段外字夾在這一段中間）就留著原矩形：一行仍是一個反白，不對半切。
    """
    current = rect
    for other in obstacles:
        if not boxes_intersect(current, other):
            continue
        left, bottom, right, top = current
        candidates = [
            (other[2], bottom, right, top),
            (left, bottom, other[0], top),
            (left, bottom, right, other[1]),
            (left, other[3], right, top),
        ]
        kept = [c for c in candidates if _coverage(c, members) > 0 and _coverage(c, members) >= min_coverage]
        if kept:
            current = max(kept, key=lambda c: _coverage(c, members))
    return current


def _coverage(rect: Box, members: Sequence[Box]) -> float:
    """段內字留在 *rect* 內的面積比例；有任何一個字不再相交就是 0。"""
    total = sum(_area(box) for box in members)
    inside = 0.0
    for box in members:
        if not boxes_intersect(rect, box):
            return 0.0
        inside += (min(rect[2], box[2]) - max(rect[0], box[0])) * (min(rect[3], box[3]) - max(rect[1], box[1]))
    return inside / total if total > 0 else 0.0


#: 單字退路：取字框中心這個比例的寬高。
_CORE_FRACTION = 0.2


def _isolates(rect: Box, members: Sequence[Box], others: Sequence[Box]) -> bool:
    return all(boxes_intersect(rect, box) for box in members) and not any(boxes_intersect(rect, o) for o in others)


def _core(box: Box) -> Box:
    cx, cy = _center_x(box), _center_y(box)
    half_w = (box[2] - box[0]) * _CORE_FRACTION / 2
    half_h = (box[3] - box[1]) * _CORE_FRACTION / 2
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def _union_all(boxes: Sequence[Box]) -> Box:
    rect = boxes[0]
    for box in boxes[1:]:
        rect = _union(rect, box)
    return rect


#: 辨字頁以字中心判定框內外：取中心這麼小的方塊當探針。
_CENTER_PROBE = 0.01


def _probe(box: Box, *, centers: bool) -> Box:
    """判定框內外用的方塊：文字層就是緊框（pdfium 的判準）；辨字頁是字中心（辨字框彼此貼合，以中心才分得開）。"""
    if not centers:
        return box
    cx, cy = _center_x(box), _center_y(box)
    return (cx - _CENTER_PROBE, cy - _CENTER_PROBE, cx + _CENTER_PROBE, cy + _CENTER_PROBE)


def _line_rect(run: Sequence[Box], probes: Sequence[Box], obstacles: Sequence[Box]) -> Box:
    """一行一個矩形：字框聯集。段外字只擦到邊緣、收一條邊仍蓋住整行時才收邊。

    收不乾淨（段外字夾在行中）就留聯集，不對半切。單字被別的字整個蓋住時，改用字框中心的一小塊；
    連中心都分不開，退回這個字的緊框，交給驗收列為反例。
    """
    rect = _union_all(run)
    nearby = [other for other in obstacles if boxes_intersect(rect, other)]
    if not nearby:
        return rect
    clipped = _clip(rect, probes, nearby)
    if _isolates(clipped, probes, nearby):
        return clipped
    if len(run) == 1:
        single = _clip(rect, probes, nearby, min_coverage=0.0)
        if _isolates(single, probes, nearby):
            return single
        core = _core(run[0])
        return core if _isolates(core, probes, nearby) else run[0]
    return rect


def line_rects(
    glyphs: Sequence[Glyph],
    obstacles: Collection[Box] = (),
    *,
    centers: bool = False,
    order: Sequence[int] | None = None,
) -> list[Box]:
    """依閱讀順序把同一行的字併成一個反白矩形（字框聯集）。

    同一行上的空白留在矩形裡。只有兩字之間的縫裡有 *obstacles*（段外字）才另起一個矩形。
    同一段其他行的字也算段外：某一行的外框蓋到別行時，收得動邊就收，收不動就留整行。
    *centers*：以字中心判定框內外（辨字頁），見 `_probe`。
    *order*：各字在整頁逐字序列裡的位置。頁內順序往回跳就另起矩形，pdfium 才不會把兩個區塊的字讀成一段。
    """
    return [rect for _, rect in line_groups(glyphs, obstacles, centers=centers, order=order)]


def line_groups(
    glyphs: Sequence[Glyph],
    obstacles: Collection[Box] = (),
    *,
    centers: bool = False,
    order: Sequence[int] | None = None,
) -> list[tuple[list[int], Box]]:
    """`line_rects` 的分組：每一行是 *glyphs* 裡哪幾個位置（依序、連續），以及這一行的矩形。"""
    lines: list[list[int]] = []
    band: Box | None = None
    previous_line: Box | None = None
    previous_box: Box | None = None
    previous_order = -1
    for position, glyph in enumerate(glyphs):
        current_order = order[position] if order is not None else position
        if (
            band is not None
            and previous_line is not None
            and previous_box is not None
            and current_order > previous_order
            and _continues_line(band, previous_line, glyph.line_box)
            and not _gap_holds_other_glyph(previous_box, glyph.box, obstacles)
        ):
            lines[-1].append(position)
            band = _union(band, glyph.line_box)
        else:
            lines.append([position])
            band = glyph.line_box
        previous_line = glyph.line_box
        previous_box = glyph.box
        previous_order = current_order
    outside = [_probe(box, centers=centers) for box in obstacles]
    groups: list[tuple[list[int], Box]] = []
    for index, line in enumerate(lines):
        others = [
            _probe(glyphs[member].box, centers=centers)
            for other, other_line in enumerate(lines)
            if other != index
            for member in other_line
        ]
        boxes = [glyphs[member].box for member in line]
        rect = _line_rect(boxes, [_probe(box, centers=centers) for box in boxes], [*outside, *others])
        groups.append((line, rect))
    return groups


def _nested(a: Box, b: Box) -> bool:
    """一個框整個落在另一個框裡（含兩框相同，例如同一位置疊印兩次的字）。"""
    return (a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]) or (
        b[0] >= a[0] and b[1] >= a[1] and b[2] <= a[2] and b[3] <= a[3]
    )


def separable_glyphs(
    located: Sequence[tuple[int, Glyph]], page_text: GlyphText | None
) -> tuple[list[tuple[int, Glyph]], list[Box]]:
    """*located*（同一頁、依序的（位置, 字））裡畫得出矩形的字，與要避開的段外字框；判準見 `_separable`。"""
    return _separable(located, page_text)


def _separable(
    located: Sequence[tuple[int, Glyph]], page_text: GlyphText | None
) -> tuple[list[tuple[int, Glyph]], list[Box]]:
    """這一段在這一頁畫得出來的字，與要避開的段外字框。

    文字層頁上，段內字與段外字的緊框若互相包含（標點整個落在下一行行首字的框裡、密排表格裡「1」落在「號」的框裡、
    同一位置疊印兩次），pdfium 的 `get_text_bounded` 不可能只框出其中一個：這種字不畫矩形。
    段內段外以字的身分分，不以座標分：疊印的兩個字框完全相同。
    """
    if page_text is None:
        return list(located), []
    extent = _union_all([glyph.box for _, glyph in located])
    member_ids = {id(glyph) for _, glyph in located}
    outside = [
        g.box for g in page_text.glyphs if g is not None and id(g) not in member_ids and boxes_intersect(g.box, extent)
    ]
    if located[0][1].ocr:
        return list(located), outside
    drawn: list[tuple[int, Glyph]] = []
    undrawn: list[Box] = []
    for index, glyph in located:
        if any(_nested(glyph.box, other) for other in outside):
            undrawn.append(glyph.box)  # 不畫的段內字也要避開：驗收不比它，相鄰的矩形就不能蓋到它
        else:
            drawn.append((index, glyph))
    return drawn, [*outside, *undrawn]

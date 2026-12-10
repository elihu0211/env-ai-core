"""把逐字序列依行分組，每行一個反白矩形。

一行一個矩形，就是這一行字框的聯集：兩字之間的空白留在裡面，反白蓋的是整行，不是把每個詞切成方塊。
只有縫裡夾著段外的字（表格同列的另一格）才另起一個矩形，免得把別人的字鋪進反白。段外字只擦到矩形邊緣時，
收一條邊仍蓋得住整行才收；收不乾淨就留整行聯集，不對半切到單字。框得乾不乾淨以 pdfium
``FPDFText_GetBoundedText``（正面積相交才算在框內）為準。
"""

from collections.abc import Sequence

from rag_ocr_core.pdf.box import Box, area, center, height, intersects, nested, union
from rag_ocr_core.pdf.glyph_text import Glyph, GlyphText

#: 兩字的行高帶重疊不到較矮那個行高的這個比例，就不算同一行。
_SAME_LINE_OVERLAP = 0.5
#: 收邊時，段內字至少要留這個比例的面積在框內：收掉鄰行伸進來的一點點可以，把整行壓成一條細線不行。
_MIN_KEPT_COVERAGE = 0.5
#: 單字被別的字整個蓋住時，退而取字框中心這個比例的寬高。
_CORE_FRACTION = 0.2
#: 辨字頁以字中心判定框內外：用中心這麼小（pt）的方塊當探針。
_CENTER_PROBE = 0.01


def line_groups(
    glyphs: Sequence[Glyph],
    obstacles: Sequence[Box] = (),
    *,
    centers: bool = False,
    order: Sequence[int] | None = None,
) -> list[tuple[list[int], Box]]:
    """依閱讀順序分行，回傳每行的（在 *glyphs* 裡的位置（連續）, 矩形）。

    *obstacles* 是段外的字框；同一段其他行的字也算段外。
    *centers* 以字中心判定框內外（辨字頁）。
    *order* 是各字在整頁逐字序列裡的位置：頁內順序往回跳就另起一行，pdfium 才不會把兩個區塊的字讀成一段。
    """
    positions = range(len(glyphs)) if order is None else order
    lines: list[list[int]] = []
    band: Box = (0.0, 0.0, 0.0, 0.0)  # 目前這一行的行高帶
    for index, glyph in enumerate(glyphs):
        if index:
            previous = glyphs[index - 1]
            if (
                positions[index] > positions[index - 1]
                and _continues_line(band, previous.line_box, glyph.line_box)
                and not _gap_holds_other_glyph(previous.box, glyph.box, obstacles)
            ):
                lines[-1].append(index)
                band = union((band, glyph.line_box))
                continue
        lines.append([index])
        band = glyph.line_box

    probes = [_probe(glyph.box, centers=centers) for glyph in glyphs]
    outside = [_probe(box, centers=centers) for box in obstacles]
    groups: list[tuple[list[int], Box]] = []
    for line_no, line in enumerate(lines):
        other_lines = [probes[i] for other_no, other in enumerate(lines) if other_no != line_no for i in other]
        rect = _line_rect([glyphs[i].box for i in line], [probes[i] for i in line], outside + other_lines)
        groups.append((line, rect))
    return groups


def separable_glyphs(
    located: Sequence[tuple[int, Glyph]], page_text: GlyphText | None
) -> tuple[list[tuple[int, Glyph]], list[Box]]:
    """*located*（同一頁、依序的（位置, 字））裡畫得出矩形的字，以及要避開的段外字框。

    文字層頁上，段內字與段外字的緊框若互相包含（標點整個落在下一行行首字的框裡、密排表格裡的「1」落在鄰格字的
    框裡、同一位置疊印兩次），pdfium 的 ``get_text_bounded`` 不可能只框出其中一個，這種字不畫矩形。
    段內段外以字的身分分、不以座標分：疊印的兩個字框完全相同。
    """
    if page_text is None:
        return list(located), []
    extent = union([glyph.box for _, glyph in located])
    members = {id(glyph) for _, glyph in located}
    outside = [g.box for g in page_text.glyphs if g is not None and id(g) not in members and intersects(g.box, extent)]
    if located[0][1].ocr:
        return list(located), outside
    drawn: list[tuple[int, Glyph]] = []
    undrawn: list[Box] = []
    for index, glyph in located:
        if any(nested(glyph.box, other) for other in outside):
            undrawn.append(glyph.box)  # 不畫的字也要避開，相鄰的矩形才不會蓋到它
        else:
            drawn.append((index, glyph))
    return drawn, outside + undrawn


def _continues_line(band: Box, previous: Box, line_box: Box) -> bool:
    shorter = min(height(band), height(line_box))
    if min(band[3], line_box[3]) - max(band[1], line_box[1]) < _SAME_LINE_OVERLAP * shorter:
        return False
    # 往回走＝換行（同一行的字由左往右排）。比中心不比左緣：緊排的字框會互相重疊。
    return center(line_box)[0] >= center(previous)[0]


def _gap_holds_other_glyph(previous: Box, following: Box, obstacles: Sequence[Box]) -> bool:
    """兩字之間的縫裡有段外字。縫再寬，中間沒有別人的字就仍是同一行。"""
    if following[0] <= previous[2]:
        return False
    gap = (previous[2], min(previous[1], following[1]), following[0], max(previous[3], following[3]))
    return any(intersects(gap, other) for other in obstacles)


def _probe(box: Box, *, centers: bool) -> Box:
    """判定框內外用的方塊：文字層是緊框本身（pdfium 的判準）；辨字頁是字中心（辨字框彼此貼合，以中心才分得開）。"""
    if not centers:
        return box
    x, y = center(box)
    return (x - _CENTER_PROBE, y - _CENTER_PROBE, x + _CENTER_PROBE, y + _CENTER_PROBE)


def _coverage(rect: Box, members: Sequence[Box]) -> float:
    """段內字留在 *rect* 內的面積比例；有任何一個字完全掉出去就是 0。"""
    total = sum(area(box) for box in members)
    inside = 0.0
    for box in members:
        if not intersects(rect, box):
            return 0.0
        inside += area((max(rect[0], box[0]), max(rect[1], box[1]), min(rect[2], box[2]), min(rect[3], box[3])))
    return inside / total if total > 0 else 0.0


def _clip(rect: Box, members: Sequence[Box], obstacles: Sequence[Box], *, min_coverage: float) -> Box:
    """把 *rect* 碰到段外字的邊往內收：每個擋路的字四個方向各試一次，取段內字留下最多的那一邊。

    不能只看段外字在左還是在右：句末換行時，下一行行首的字落在這一行矩形的左下角，收左緣會切掉段內的字，
    該收的是下緣。四個方向都留不住 *min_coverage*（段外字夾在這一段中間）就維持原矩形。
    """
    for other in obstacles:
        if not intersects(rect, other):
            continue
        left, bottom, right, top = rect
        trimmed: list[Box] = [
            (other[2], bottom, right, top),
            (left, bottom, other[0], top),
            (left, bottom, right, other[1]),
            (left, other[3], right, top),
        ]
        coverage, best = max(((_coverage(c, members), c) for c in trimmed), key=lambda scored: scored[0])
        if coverage > 0 and coverage >= min_coverage:
            rect = best
    return rect


def _isolates(rect: Box, members: Sequence[Box], others: Sequence[Box]) -> bool:
    """*rect* 框到全部段內字、且框不到任何段外字。"""
    return all(intersects(rect, box) for box in members) and not any(intersects(rect, other) for other in others)


def _core(box: Box) -> Box:
    x, y = center(box)
    half_width = (box[2] - box[0]) * _CORE_FRACTION / 2
    half_height = (box[3] - box[1]) * _CORE_FRACTION / 2
    return (x - half_width, y - half_height, x + half_width, y + half_height)


def _line_rect(boxes: Sequence[Box], probes: Sequence[Box], obstacles: Sequence[Box]) -> Box:
    """一行的矩形：字框聯集，段外字只擦到邊緣時收邊。

    單字連收邊都分不開時，依序退到字中心的一小塊、這個字的緊框。
    """
    rect = union(boxes)
    nearby = [other for other in obstacles if intersects(rect, other)]
    if not nearby:
        return rect
    clipped = _clip(rect, probes, nearby, min_coverage=_MIN_KEPT_COVERAGE)
    if _isolates(clipped, probes, nearby):
        return clipped
    if len(boxes) > 1:
        return rect
    shrunk = _clip(rect, probes, nearby, min_coverage=0.0)
    if _isolates(shrunk, probes, nearby):
        return shrunk
    core = _core(boxes[0])
    return core if _isolates(core, probes, nearby) else boxes[0]

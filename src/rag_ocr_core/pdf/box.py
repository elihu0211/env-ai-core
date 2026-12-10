"""PDF 頁面上的矩形與它的運算。

座標一律是 PDF 頁面使用者空間：pt、原點左下、未套 ``/Rotate``、絕對座標（不相對於 crop box）。
pdfium 的字框本來就在這個座標系，pdf.js 的 ``viewport.convertToViewportPoint`` 也直接吃它；
crop box、旋轉與原點翻轉只在兩端各換算一次（辨字見 `glyphs.PageFrame`，顯示由 pdf.js 負責）。
"""

from collections.abc import Sequence

type Box = tuple[float, float, float, float]
"""``(left, bottom, right, top)``。"""


def union(boxes: Sequence[Box]) -> Box:
    """包住全部 *boxes* 的最小矩形；*boxes* 不可為空。"""
    lefts, bottoms, rights, tops = zip(*boxes, strict=True)
    return (min(lefts), min(bottoms), max(rights), max(tops))


def height(box: Box) -> float:
    return box[3] - box[1]


def area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def intersects(a: Box, b: Box) -> bool:
    """正面積相交（pdfium ``GetBoundedText`` 的判準）；只有邊相接不算。"""
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def contains_center(region: Box, box: Box) -> bool:
    """*box* 的中心是否落在 *region* 內（含邊界）。"""
    x, y = center(box)
    return region[0] <= x <= region[2] and region[1] <= y <= region[3]


def nested(a: Box, b: Box) -> bool:
    """其中一個框整個落在另一個框裡（含兩框相同，例如同一位置疊印兩次的字）。"""
    return (a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]) or (
        b[0] >= a[0] and b[1] >= a[1] and b[2] <= a[2] and b[3] <= a[3]
    )

"""跨頁重複的頁首頁尾：頁緣上與正文隔開、整份文件好幾頁都出現的行。

Docling 的版面模型會把頁首頁尾標成 furniture 層、不進切片；它漏標的那些（常見於 Word 轉出的 PDF 與頁碼）
仍會進切片文字，檢索與引用反白都被它污染。這一層用證據補上，不靠寫死的頁面位置：

- 頁首頁尾是緊貼頁緣、與正文隔開的幾行。從頁緣向內，把行依間距分成一塊一塊（兩行之間空了至少一個行高就另起一塊），
  只有整塊都落在頁緣帶內的才是候選；連著正文走下去的行（表格列、貼著頁緣的表單欄位）整塊不算。
  候選塊裡的行，簽章在 `MIN_PAGES` 頁以上重複才拿掉。
- 頁緣帶＝顯示座標（套過 /Rotate 與 crop box）頁高上下各 `MARGIN_BAND`，隨頁面實際尺寸與旋轉走，不假設 A4。
- 一行＝逐字序列裡兩個換行之間的字（pdfium 與辨字都以換行分行）。簽章把數字換成同一個記號：
  「第 3 頁」與「第 4 頁」是同一行；整行只有羅馬數字也算頁碼。
- 版面判成表格的範圍（`keep_out`）不動：跨頁重複的表頭是內容。
- 只有文字層的頁參與計數（辨字前的掃描頁沒有字可數）；拿掉時文字層頁與辨字頁一視同仁，辨字頁靠辨出的文字比對。
- 簽章只由整份原檔決定，續跑時重算得到同一組，切片不因斷點續跑而不同。
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from rag_ocr_core.pdf.glyphs import PageFrame
from rag_ocr_core.pdf.text_geometry import Box, GlyphText

__all__ = ["MARGIN_BAND", "MIN_PAGES", "RepeatedFurniture", "detect_repeated_furniture"]

#: 顯示座標頁高上下各這一段是頁緣帶。取 8%：A4 的頁首標題約在 93%、第一行正文約在 89%，帶外的字不會被誤算。
MARGIN_BAND = 0.08
#: 同一行至少出現在這麼多頁的頁緣候選塊，才算頁首頁尾。更少的重複（兩頁相同的標題）留作內容。
MIN_PAGES = 3
#: 兩行之間的空白至少是上一行行高的這個倍數，就分成兩塊。正文行距空白不到一個行高，頁首與正文之間通常不止。
BLOCK_GAP = 1.0

_DIGITS = re.compile(r"\d+")
_ROMAN_ONLY = re.compile(r"[\W_]*[ivxlcdm]+[\W_]*", re.IGNORECASE)
_NEWLINES = "\r\n"


def _signature(line: str) -> str:
    squeezed = "".join(line.split())
    if _ROMAN_ONLY.fullmatch(squeezed):
        return "#"
    return _DIGITS.sub("#", squeezed)


def _center_in(box: Box, region: Box) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


@dataclass(frozen=True, slots=True)
class _Line:
    start: int
    end: int
    """字元區間（不含行尾的換行）。"""
    signature: str
    box: Box
    """使用者空間。"""
    top: float
    bottom: float
    """顯示座標（pt、左上原點）。"""


def _lines(glyphs: GlyphText, page_no: int, frame: PageFrame) -> list[_Line]:
    lines: list[_Line] = []
    start = 0
    for index in range(len(glyphs.text) + 1):
        if index < len(glyphs.text) and glyphs.text[index] not in _NEWLINES:
            continue
        framed = [g for g in glyphs.glyphs[start:index] if g is not None and g.page == page_no]
        signature = _signature(glyphs.text[start:index])
        if framed and signature:
            displayed = [frame.to_display_box(g.box) for g in framed]
            box = (
                min(g.box[0] for g in framed),
                min(g.box[1] for g in framed),
                max(g.box[2] for g in framed),
                max(g.box[3] for g in framed),
            )
            lines.append(
                _Line(start, index, signature, box, min(d[1] for d in displayed), max(d[3] for d in displayed))
            )
        start = index + 1
    return lines


def _margin_blocks(glyphs: GlyphText, page_no: int, frame: PageFrame) -> list[list[_Line]]:
    """頁緣候選塊：由頁緣向內依間距分塊，整塊都在頁緣帶內的那幾塊。上、下兩側各做一次。"""
    _, height = frame.display_size
    band = MARGIN_BAND * height
    lines = _lines(glyphs, page_no, frame)
    blocks: list[list[_Line]] = []
    for span in (
        [(line, line.top, line.bottom) for line in lines],  # 上緣：離頁緣的距離就是顯示座標
        [(line, height - line.bottom, height - line.top) for line in lines],  # 下緣：翻成離下緣的距離
    ):
        block: list[tuple[_Line, float, float]] = []
        for member in sorted(span, key=lambda item: item[1]):
            if block and member[1] - block[-1][2] >= BLOCK_GAP * (block[-1][2] - block[-1][1]):
                blocks.extend(_inside_band(block, band))
                block = []
            block.append(member)
        blocks.extend(_inside_band(block, band))
    return blocks


def _inside_band(block: list[tuple[_Line, float, float]], band: float) -> list[list[_Line]]:
    """整塊（最遠的那一行的遠緣）都在頁緣帶內才是候選。"""
    if block and max(far for _, _, far in block) <= band:
        return [[line for line, _, _ in block]]
    return []


@dataclass(frozen=True, slots=True)
class RepeatedFurniture:
    """整份文件裡重複出現的頁緣行簽章。"""

    signatures: frozenset[str]

    def strip(self, glyphs: GlyphText, page_no: int, frame: PageFrame, keep_out: Sequence[Box] = ()) -> GlyphText:
        """拿掉這一頁頁緣候選塊裡簽章重複的行（連同行尾的換行）；落在 *keep_out*（使用者空間）內的行不動。"""
        if not self.signatures:
            return glyphs
        dropped = [
            line
            for block in _margin_blocks(glyphs, page_no, frame)
            for line in block
            if line.signature in self.signatures and not any(_center_in(line.box, region) for region in keep_out)
        ]
        if not dropped:
            return glyphs
        gone = [False] * len(glyphs.text)
        for line in dropped:
            end = line.end
            if glyphs.text[end : end + 2] == "\r\n":
                end += 2
            elif glyphs.text[end : end + 1] and glyphs.text[end] in _NEWLINES:
                end += 1
            for index in range(line.start, end):
                gone[index] = True
        kept = [index for index, drop in enumerate(gone) if not drop]
        return GlyphText("".join(glyphs.text[i] for i in kept), tuple(glyphs.glyphs[i] for i in kept))


def detect_repeated_furniture(pages: Iterable[tuple[int, GlyphText, PageFrame]]) -> RepeatedFurniture:
    """逐頁 (頁碼, 逐字序列, 頁面框) → 頁緣候選塊裡、至少在 `MIN_PAGES` 頁重複的行簽章。"""
    seen: dict[str, set[int]] = defaultdict(set)
    for page_no, glyphs, frame in pages:
        for block in _margin_blocks(glyphs, page_no, frame):
            for line in block:
                seen[line.signature].add(page_no)
    return RepeatedFurniture(frozenset(signature for signature, found in seen.items() if len(found) >= MIN_PAGES))

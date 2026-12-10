"""帶著每個字 PDF 座標的文字。

引用反白以切片自帶的座標錨定，不在顯示時比對字串：切片文字直接由逐字序列串成，座標在同一刻記下，
任何一段字元範圍都對得到確切的字框。本模組是純 Python，不需要任何 extra。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Self

from rag_ocr_core.pdf.box import Box

type OcrWord = tuple[str, float, Sequence[Sequence[float]]]
"""RapidOCR ``word_results`` 的一個元素：(文字, 信心, 四點框 [[x, y] × 4]，影像像素、左上原點)。"""


@dataclass(frozen=True, slots=True)
class Glyph:
    """一個字在頁面上的位置。"""

    page: int
    """1 起算。"""
    box: Box
    """緊框：反白矩形由它合併，pdfium 的 ``get_text_bounded`` 也以它判定字在不在框內。"""
    line_box: Box
    """判斷同一行用的框。文字層取字型的完整高度（pdfium loose box），同一行的字等高，「一」「，」這類緊框很扁的字
    才不會被當成另一行；辨字的單字框本來就是整行高，兩者相同。"""
    ocr: bool = False
    """字框來自辨字（掃描頁）：框彼此貼合，框內外要以字中心判定。"""


@dataclass(frozen=True, slots=True)
class GlyphText:
    """文字與逐字字框，``glyphs[i]`` 對應 ``text[i]``（Python code point）。

    ``None`` 表示這個字沒有字框：空白、換行，以及組切片時加入的合成字（如表格切片的「【表格】…；」）。
    它們不畫反白。
    """

    text: str
    glyphs: tuple[Glyph | None, ...]

    def __post_init__(self) -> None:
        if len(self.text) != len(self.glyphs):
            raise ValueError(f"文字 {len(self.text)} 字，字框 {len(self.glyphs)} 個")

    def __len__(self) -> int:
        return len(self.text)

    def __add__(self, other: GlyphText) -> GlyphText:
        return GlyphText(self.text + other.text, self.glyphs + other.glyphs)

    @classmethod
    def plain(cls, text: str) -> Self:
        """沒有字框的合成文字。"""
        return cls(text, (None,) * len(text))

    @classmethod
    def join(cls, separator: str, parts: Iterable[GlyphText]) -> GlyphText:
        """以沒有字框的 *separator* 串接。"""
        joiner = cls.plain(separator)
        joined = cls.plain("")
        for index, part in enumerate(parts):
            joined = joined + joiner + part if index else part
        return joined

    def slice(self, start: int, end: int) -> GlyphText:
        return GlyphText(self.text[start:end], self.glyphs[start:end])

    def select(self, indices: Sequence[int]) -> GlyphText:
        """依 *indices* 挑字組成新的序列。"""
        return GlyphText("".join(self.text[i] for i in indices), tuple(self.glyphs[i] for i in indices))

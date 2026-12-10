"""PDF 文字層預檢——判斷檔案是否該改走辨字。

純文字抽字解析只做抽字：影像頁抽不出任何字，任務仍標完成、切片為 0。
入庫端與補救 CLI 共用同一個判準，避免兩邊各寫一份而漂移。

每一頁都看。全部抽不出字視為掃描件。有的有字、有的沒字時，沒字的那頁還要有影像才算掃描頁；
沒有影像的空白頁不把整份送去辨字。抽出的文字若是亂碼，也算要辨字：私用區、U+FFFD、未指派字，以及字型對應錯到與預期用字
無關的文字（緬甸文、僧伽羅文等合法 Unicode，見 `_MIN_CORPUS_SCRIPT_RATIO`）。逐頁決定取文字層或辨字時，
呼叫端也以 `page_has_usable_text` 判斷。
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import BinaryIO

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

_CID = re.compile(r"\(cid:\d+")
#: 這一頁的字（去空白後）屬於預期用字的比例低於此值＝亂碼文字層，改走辨字。預期用字＝CJK（含標準字、
#: 擴充區、注音、全形標點）、ASCII、拉丁與希臘字母、一般標點與符號（■□○✓、箭頭、框線）。字型 ToUnicode 錯對到
#: 緬甸文、僧伽羅文、泰文、阿拉伯文等合法 Unicode 時，舊判準（私用區、U+FFFD、未指派字）看不出來。
#: 實測亂碼文字層頁的比例最高約 0.71；正常頁最低約 0.86（Wingdings 項目符號落在私用區），大多 ≥0.92。取兩者之間。
_MIN_CORPUS_SCRIPT_RATIO = 0.8
#: 太短的頁（頁碼、頁首）不做用字比例判斷。
_MIN_SCRIPT_CHARS = 20
_MIN_PUNCT_CHARS = 20
_GARBLED_RATIO = 0.5
_CJK_RATIO = 0.05
_PUNCT_RATIO = 0.4


def _page_text(page: pdfium.PdfPage) -> str:
    text_page = page.get_textpage()
    try:
        return text_page.get_text_bounded() or ""
    finally:
        text_page.close()


def _has_image(page: pdfium.PdfPage) -> bool:
    return any(True for _ in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]))


def _is_garbled_char(ch: str) -> bool:
    cp = ord(ch)
    if 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFF or 0x100000 <= cp <= 0x10FFFF:
        return True
    if cp == 0xFFFD or 0x80 <= cp <= 0x9F:
        return True
    return unicodedata.category(ch) == "Cn"


def _is_cjk(cp: int) -> bool:
    return (
        0x2E80 <= cp <= 0x9FFF
        or 0xF900 <= cp <= 0xFAFF
        or 0x20000 <= cp <= 0x2FA1F
        or 0xAC00 <= cp <= 0xD7AF
        or 0x3040 <= cp <= 0x30FF
    )


def _is_corpus_script(cp: int) -> bool:
    return (
        cp < 0x80
        or _is_cjk(cp)
        or 0x2000 <= cp <= 0x2BFF
        or 0xFE30 <= cp <= 0xFE4F
        or 0xFF00 <= cp <= 0xFFEF
        or 0x00A0 <= cp <= 0x024F
        or 0x0370 <= cp <= 0x03FF
        or 0x30000 <= cp <= 0x3FFFF
    )


def _is_ascii_punct(cp: int) -> bool:
    return 0x21 <= cp <= 0x2F or 0x3A <= cp <= 0x40 or 0x5B <= cp <= 0x60 or 0x7B <= cp <= 0x7E


def _text_unusable(text: str) -> bool:
    if _CID.search(text):
        return True
    chars = [ch for ch in text if not ch.isspace()]
    if not chars:
        return False
    if sum(_is_garbled_char(ch) for ch in chars) / len(chars) >= _GARBLED_RATIO:
        return True
    if len(chars) >= _MIN_SCRIPT_CHARS and (
        sum(_is_corpus_script(ord(ch)) for ch in chars) / len(chars) < _MIN_CORPUS_SCRIPT_RATIO
    ):
        return True
    if len(chars) < _MIN_PUNCT_CHARS:
        return False
    cjk = sum(_is_cjk(ord(ch)) for ch in chars)
    punct = sum(_is_ascii_punct(ord(ch)) for ch in chars)
    return cjk / len(chars) < _CJK_RATIO and punct / len(chars) > _PUNCT_RATIO


#: 影像覆蓋整頁面積的比例達此值、文字層又只有零星字（頁首頁尾、圖說），視為掃描頁／圖片頁：主體在圖裡，改走辨字。
#: 實測（影像物件聯集面積）：覆蓋 ≥0.5 的頁約占 2.7%；主體是甘特圖、表格截圖、公告時，辨字多出 1000～1600 字；
#: 只多出數十字的是整頁照片下方的圖說。
_MIN_IMAGE_COVERAGE = 0.5
#: 影像頁的文字層字數（去空白）上限。文字層只有頁首頁尾與圖說時約 60～150 字（實測中位數約 84，p90 約 147）；
#: 超過就是文字為主的頁，圖只是插圖，不辨字（辨字會丟掉原生字框）。
_MAX_IMAGE_PAGE_TEXT_CHARS = 150
#: 影像聯集面積用的格點數（每邊）。
_COVERAGE_GRID = 64


def _image_coverage(page: pdfium.PdfPage) -> float:
    """影像物件（含 Form XObject 內的）聯集占頁面的比例，以 `_COVERAGE_GRID` 格點近似。"""
    width, height = page.get_size()
    if width <= 0 or height <= 0:
        return 0.0
    n = _COVERAGE_GRID
    covered: set[tuple[int, int]] = set()
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=5):
        left, bottom, right, top = obj.get_bounds()
        x0, x1 = max(0.0, left) / width, min(width, right) / width
        y0, y1 = max(0.0, bottom) / height, min(height, top) / height
        if x1 <= x0 or y1 <= y0:
            continue
        covered.update(
            (gx, gy)
            for gx in range(int(x0 * n), min(n, int(x1 * n) + 1))
            for gy in range(int(y0 * n), min(n, int(y1 * n) + 1))
        )
    return len(covered) / (n * n)


#: 字形大小的向量路徑（寬高都在此範圍 pt）：中文若是向量路徑畫的（常見於 PPT 或排版軟體匯出時轉外框的字型），
#: 文字層沒有那些字，只剩數字與英文。路徑物件的大小落在字形範圍，表格框線（細長）與整頁底色（巨大）不計。
_PATH_GLYPH_MIN_SIZE = 3.0
_PATH_GLYPH_MAX_SIZE = 40.0
#: 字形大小的路徑至少這麼多、且不少於文字層可見字數，才判為「看得見的字主要是路徑」。
#: 實測：中文以路徑畫的頁，路徑數約 100～1000、文字層 0～150 字；一般圖表頁路徑數最多約 200、文字層仍有數百字
#: （比值約 0.72），不會達標。
_MIN_PATH_GLYPHS = 100
#: 路徑畫的中文頁，文字層裡幾乎沒有中文（只剩數字與英文）；文字層有這麼多中文就是真的文字層，
#: 路徑多是圖表的資料點或標記。
#: 實測：真正以路徑畫中文的頁，文字層中文字數為 0；被同一條規則誤判的圖表頁（散布圖、折線圖、箱型圖，
#: 圖說與表格是原生文字）最少 20。取兩者之間。
_MAX_CJK_IN_PATH_DRAWN_PAGE = 10


def _path_glyphs_dominate(page: pdfium.PdfPage, visible_chars: int) -> bool:
    """字形大小的向量路徑，數量是否達 `_MIN_PATH_GLYPHS` 且不少於文字層可見字數。數夠了就停，不必掃完整頁。"""
    needed = max(_MIN_PATH_GLYPHS, visible_chars)
    found = 0
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH], max_depth=5):
        left, bottom, right, top = obj.get_bounds()
        if (
            _PATH_GLYPH_MIN_SIZE <= right - left <= _PATH_GLYPH_MAX_SIZE
            and _PATH_GLYPH_MIN_SIZE <= top - bottom <= _PATH_GLYPH_MAX_SIZE
        ):
            found += 1
            if found >= needed:
                return True
    return False


#: 文字層（含落在頁面以外的）字元數上限。有的 PDF 在每一頁的內容流裡塞整份文件的文字、靠頁面窗口裁掉，
#: 一頁動輒 9～26 萬字元；docling-parse 解這種頁單頁要幾分鐘到幾小時，逾時後該頁被隔離、內容整頁遺失。
#: 超過此值的頁，文字層不是這一頁的內容，改走辨字（且不能讓 Docling 讀到那層文字，見 `rasterize`）。
#: 實測（含頁外字元）：絕大多數頁 ≤5,000 字元，其餘到 20,000 字元為止都是正常文件；20,000～40,000 之間沒有頁，
#: 再往上是把整份文件文字塞進每一頁的異常檔（每頁 4.8～26.6 萬）。取空檔中間。
#: 9.2 萬字元的一頁 Docling 轉換約 218 秒，25 萬字元的頁超過 900 秒逾時。
_MAX_TEXT_LAYER_CHARS = 30_000


def text_layer_overloaded(page: pdfium.PdfPage) -> bool:
    """文字層的字元數（含頁外）多到 docling-parse 解不動，超過 `_MAX_TEXT_LAYER_CHARS`。"""
    text_page = page.get_textpage()
    try:
        return text_page.count_chars() > _MAX_TEXT_LAYER_CHARS
    finally:
        text_page.close()


def page_has_usable_text(page: pdfium.PdfPage) -> bool:
    """這一頁帶有可用文字（非空、非亂碼、不是「大圖＋零星標註」）。

    逐頁決策用：有文字層的頁面不能點陣化，否則文字層就丟了；所以主體在圖裡的頁（影像覆蓋 ≥`_MIN_IMAGE_COVERAGE`
    且文字 ≤`_MAX_IMAGE_PAGE_TEXT_CHARS` 字）也判為不可用，圖裡的字才進得了索引。中文是向量路徑畫的頁
    （字形大小的路徑多過文字層的字，見 `_path_glyphs_dominate`；文字層裡有中文的不算，那是圖表）同理：
    文字層只剩數字與英文，中文整段遺失。文字層塞了整份文件文字的頁（`text_layer_overloaded`）也判為不可用。
    """
    if text_layer_overloaded(page):
        return False
    text = _page_text(page)
    if not text.strip() or _text_unusable(text):
        return False
    visible = len("".join(text.split()))
    if visible <= _MAX_IMAGE_PAGE_TEXT_CHARS and _image_coverage(page) >= _MIN_IMAGE_COVERAGE:
        return False
    if sum(_is_cjk(ord(ch)) for ch in text) >= _MAX_CJK_IN_PATH_DRAWN_PAGE:
        return True
    return not _path_glyphs_dominate(page, visible)


def page_is_pure_text(page: pdfium.PdfPage) -> bool:
    """這一頁為無影像物件之純文字頁面（可旁路跳過視覺與圖區轉寫分析）。"""
    return page_has_usable_text(page) and not _has_image(page)


def pdf_has_no_text_layer(source: bytes | Path | BinaryIO) -> bool:
    """每一頁都沒有文字，或有頁面沒有可用文字且含影像、或文字不可用時回 True。

    ``source`` 給路徑或可定位（seekable）的二進位串流時，pdfium 只依需要讀取檔案的片段，
    大檔不必整份載入記憶體；給 ``bytes`` 則整份已在記憶體裡。串流在呼叫結束後位置不保證，
    呼叫端需要時自行 ``seek``。不渲染頁面。
    無法開啟（加密、損毀）時例外往外拋，由呼叫端決定降級。"""
    with pdfium.PdfDocument(source) as pdf:
        total = len(pdf)
        if total == 0:
            return False
        any_non_empty = False
        for index in range(total):
            page = pdf[index]
            try:
                text = _page_text(page)
                if text.strip():
                    any_non_empty = True
                    if _text_unusable(text):
                        return True
                elif _has_image(page):
                    return True
            finally:
                page.close()
        return not any_non_empty

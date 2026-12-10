"""PDF／Office 表格補充切片的文字格式：寫入端（文件解析管線切塊時產生）與讀取端（檢索、精排後的
候選收斂、片段定位）共用這一份定義。

一個切片長這樣，句與句以「；」分隔：

    【表格】<表名>（第 N 頁）；<表頭列>；<資料列>；…；註：上列「小計」涵蓋期間為 …，不是單一期間的數字；…

標題句與期間註記是系統寫的，其餘每一句都是原文的一列（儲存格依序以空白相連）。
"""

import re
from collections.abc import Callable, Iterable, Sequence
from typing import Final

__all__ = [
    "SENTENCE_SEPARATOR",
    "TABLE_CHUNK_MARKER",
    "is_table_chunk",
    "pack_table_rows",
    "table_chunk_page",
    "table_chunk_source_text",
    "table_chunk_text",
    "table_row_text",
    "table_title",
]

#: 補充切片的標記，置於切片第一句開頭。判定「這是系統產生的切片」（重建時只清這種、不碰解析產生的切片）
#: 與讀出頁碼都靠它。
TABLE_CHUNK_MARKER: Final = "【表格】"

#: 句子切分對 PDF 來源只在 `。！？；` 切句，「；」是唯一能讓一列成為一句的分隔。
SENTENCE_SEPARATOR: Final = "；"

_PAGE_IN_TITLE = re.compile(r"^" + re.escape(TABLE_CHUNK_MARKER) + r".*（第 (\d+) 頁）")
#: 期間註記（「註：上列「合計」涵蓋期間為 …」）：現行寫入端不再產生，舊切片裡可能還有，讀取時照樣剝掉。
_PERIOD_NOTE = re.compile(r"^註：上列「[^」]+」涵蓋期間為 .+，不是單一期間的數字$")


def table_title(caption: str, page: int) -> str:
    """標題句：標記＋表名＋頁碼（沒有表名時只有頁碼）。"""
    return TABLE_CHUNK_MARKER + (f"{caption}（第 {page} 頁）" if caption else f"（第 {page} 頁）")


def is_table_chunk(content: str | None) -> bool:
    return content is not None and content.startswith(TABLE_CHUNK_MARKER)


def table_chunk_page(content: str | None) -> int | None:
    """補充切片標題句裡的頁碼（沒有或不是補充切片回 None）。"""
    if not content:
        return None
    m = _PAGE_IN_TITLE.match(content.split(SENTENCE_SEPARATOR, 1)[0])
    return int(m.group(1)) if m else None


def table_chunk_source_text(content: str) -> str:
    """表格切片裡出自原文的部分：逐列一行，去掉標題句與期間註記。不是表格切片就原樣回傳。

    與解析器把同一張表攤平成的文字比對重疊時用：標題與註記不在原檔裡，留著只會壓低重疊程度。
    """
    if not is_table_chunk(content):
        return content
    rows = content.split(SENTENCE_SEPARATOR)[1:]
    return "\n".join(r for r in rows if r and not _PERIOD_NOTE.match(r))


def table_row_text(cells: Iterable[str]) -> str:
    """一列的文字：非空儲存格依序以空白相連（與原文字層同序）；格內的「；」換成全形逗號——一字換一字，
    各格在列文字裡的位置不變，「；」仍只當句界。"""
    return " ".join(c for c in cells if c).replace(SENTENCE_SEPARATOR, "，")


def pack_table_rows[R](
    rows: Sequence[R], *, head_len: int, row_len: Callable[[R], int], max_chars: int
) -> list[list[R]]:
    """表頭之後的資料列依字數上限分段（每段都會重複標題與表頭，`head_len` 是兩者含分隔的長度）。

    加上下一列會超過上限就另起一段；每段至少一列，單列超長也自成一段。沒有資料列時回一個空段（只有表頭的切片）。
    """
    groups: list[list[R]] = []
    current: list[R] = []
    size = head_len
    for row in rows:
        length = row_len(row)
        if current and size + length + 1 > max_chars:
            groups.append(current)
            current, size = [], head_len
        current.append(row)
        size += length + 1
    groups.append(current)
    return groups


def table_chunk_text(head: Sequence[str], rows: Sequence[str]) -> str:
    """標題、表頭與各列以「；」相連，結尾也帶「；」。"""
    return SENTENCE_SEPARATOR.join([*head, *rows]) + SENTENCE_SEPARATOR

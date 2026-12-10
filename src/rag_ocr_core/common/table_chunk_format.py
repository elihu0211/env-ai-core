"""表格切塊的文字格式，寫入端（解析切塊）與讀取端（檢索收斂、片段定位）共用。

    【表格】<表名>（第 N 頁）；<表頭列>；<資料列>；…；

句與句以「；」分隔。標題句是系統寫的，其餘每句是原文的一列（儲存格依序以空白相連）。
"""

import re
from collections.abc import Callable, Iterable, Sequence
from typing import Final

#: 表格切塊第一句的開頭。重建時只清帶這個標記的切塊，不動解析產生的其他切塊。
TABLE_CHUNK_MARKER: Final = "【表格】"

#: 消費端切句只在句末標點與「；」斷開，用「；」才能讓一列成為一句。
SENTENCE_SEPARATOR: Final = "；"

_PAGE_IN_TITLE = re.compile(r"^" + re.escape(TABLE_CHUNK_MARKER) + r".*（第 (\d+) 頁）")


def table_title(caption: str, page: int) -> str:
    """標題句：標記＋表名＋頁碼（沒有表名時只有頁碼）。"""
    return TABLE_CHUNK_MARKER + (f"{caption}（第 {page} 頁）" if caption else f"（第 {page} 頁）")


def is_table_chunk(content: str | None) -> bool:
    return content is not None and content.startswith(TABLE_CHUNK_MARKER)


def table_chunk_page(content: str | None) -> int | None:
    """標題句裡的頁碼；不是表格切塊回 None。"""
    if not content:
        return None
    m = _PAGE_IN_TITLE.match(content.split(SENTENCE_SEPARATOR, 1)[0])
    return int(m.group(1)) if m else None


def table_chunk_source_text(content: str) -> str:
    """表格切塊裡出自原文的部分（逐列一行，不含標題句）；不是表格切塊就原樣回傳。"""
    if not is_table_chunk(content):
        return content
    rows = content.split(SENTENCE_SEPARATOR)[1:]
    return "\n".join(row for row in rows if row)


def table_row_text(cells: Iterable[str]) -> str:
    """一列的文字：非空儲存格依序以空白相連。格內的「；」換成全形逗號，一字換一字，各格的字元位置不變。"""
    return " ".join(c for c in cells if c).replace(SENTENCE_SEPARATOR, "，")


def pack_table_rows[R](
    rows: Sequence[R], *, head_len: int, row_len: Callable[[R], int], max_chars: int
) -> list[list[R]]:
    """資料列依字數上限分段。每段都重複標題與表頭，*head_len* 是兩者含分隔的長度。

    每段至少一列，超長的列自成一段；沒有資料列時回一個空段（只有表頭的切塊）。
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

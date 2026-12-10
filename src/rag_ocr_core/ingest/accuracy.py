"""辨字結果對人工答案的評分。純函式，不需任何 extra。"""

import heapq
import re
import unicodedata
from enum import StrEnum

#: 目錄的點線是排版，辨字模型不會輸出，不計分。「…」「．」經 NFKC 都成半形點。
_LEADERS = re.compile(r"[.‧·⋯]{4,}")
#: 標記已經對給某一行答案的位置；答案正規化後不會含它。
_USED = "\0"


class FieldOutcome(StrEnum):
    """一個欄位的辨字結果對不對，以及錯值會不會被人工覆核攔下。"""

    RIGHT = "right"
    CAUGHT = "caught"
    """錯或沒讀到，信心低於門檻，會交人工。"""
    SILENT = "silent"
    """錯值卻信心達門檻，直接放行；比讀不到更危險。"""


def normalize(text: str) -> str:
    """比對前正規化：全形與半形視為同字（NFKC），空白不計。"""
    return "".join(unicodedata.normalize("NFKC", text).split())


def edit_distance(a: str, b: str) -> int:
    """把 *a* 改成 *b* 最少要增、刪、改幾個字。"""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        diagonal, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            diagonal, row[j] = row[j], min(diagonal + (x != y), row[j] + 1, row[j - 1] + 1)
    return row[-1]


def _closest_span(line: str, text: str) -> tuple[int, int, int]:
    """*text* 中與 *line* 最像的一段：（最少增刪改字數, 起, 迄）。"""
    row = [(0, j) for j in range(len(text) + 1)]  # (代價, 該段起點)；起點任意
    for i, char in enumerate(line, start=1):
        diagonal, row[0] = row[0], (i, 0)
        for j, other in enumerate(text, start=1):
            substitute = (diagonal[0] + (char != other), diagonal[1])
            diagonal, row[j] = row[j], min(substitute, (row[j][0] + 1, row[j][1]), (row[j - 1][0] + 1, row[j - 1][1]))
    end = min(range(len(row)), key=lambda j: (row[j][0], -j))  # 同代價取較長的段
    return row[end][0], row[end][1], end


def _locate(line: str, text: str) -> tuple[int, int, int]:
    """同 `_closest_span`；整行原樣出現時不必跑 DP。"""
    start = text.find(line)
    return (0, start, start + len(line)) if start >= 0 else _closest_span(line, text)


def char_accuracy(truth: str, ocr: str) -> float:
    """字元正確率 = 1 −（錯字＋漏字＋多讀的字）÷ 答案字數。

    答案逐行到辨字全文中找，所以表格與多欄的讀序不影響結果；每段辨字結果只能對給一行。答案沒有可計分的字時拋
    ``ValueError``。
    """
    lines = list(filter(None, (_LEADERS.sub("", normalize(line)) for line in truth.splitlines())))
    if not lines:
        raise ValueError("truth has no scorable characters")

    rest = _LEADERS.sub("", normalize(ocr))
    # 對得上的字最多的行先對，同分取錯字少的：短行先對會從相近的長行中間挖走字，一個錯字算成好幾個。
    pending: list[tuple[int, int, str, int, str]] = []  # (−對得上的字數, 錯字數, 行, 段起點, 段文字)

    def queue(line: str) -> None:
        cost, start, end = _locate(line, rest)
        heapq.heappush(pending, (cost - len(line), cost, line, start, rest[start:end]))

    for line in lines:
        queue(line)
    errors = 0
    while pending:
        _, cost, line, start, span = heapq.heappop(pending)
        end = start + len(span)
        if rest[start:end] != span:  # 被別的行用掉了，重找。錯字數只會變多，排在後面不會漏掉更好的
            queue(line)
            continue
        errors += cost
        rest = rest[:start] + _USED * len(span) + rest[end:]  # 長度不變，其他行記的位置仍然有效
    errors += len(rest.replace(_USED, ""))
    return max(0.0, 1 - errors / sum(map(len, lines)))


def field_outcome(expected: str, text: str | None, score: float | None, *, min_score: float) -> FieldOutcome:
    """比一個欄位。*text*、*score* 是辨字結果（沒讀到是 None），*min_score* 是交人工的信心門檻。"""
    got = normalize(text or "")
    if got == normalize(expected):
        return FieldOutcome.RIGHT
    if got and (score or 0.0) >= min_score:
        return FieldOutcome.SILENT
    return FieldOutcome.CAUGHT

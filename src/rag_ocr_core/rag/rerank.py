"""RAG 精排：cross-encoder 精排的值型別、錯誤、分數排序與降級。

本模組只提供機制。精排不可用時要不要沿用原排序（`rerank_fail_open`）、還要攔哪些例外，由呼叫端決定。
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

DEFAULT_RERANK_TIMEOUT_S = 20.0


class RerankUnavailableError(RuntimeError):
    """精排服務連不上、逾時或回錯誤。

    *retryable* 只在「晚一點同一個請求就可能成功」時為真：背壓的 503、連線被拒或重置。逾時不算，
    重試只會讓使用者再等一個 timeout。
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class RerankResult:
    """一個候選的精排分數；*index* 是它在送出的文件清單裡的位置，呼叫端據此對回自己的物件。"""

    index: int
    score: float


def filter_by_rerank_score[T](
    items: Sequence[T],
    ranked: Sequence[RerankResult],
    *,
    tau: float,
    tiebreak_key: Callable[[T], str],
) -> list[tuple[T, float]]:
    """依精排分數遞減回傳（候選, 分數），濾掉低於 *tau* 的。

    同分以 *tiebreak_key* 定序，因為精排服務的回傳順序不保證穩定。
    """
    ranked_sorted = sorted(ranked, key=lambda r: (-r.score, tiebreak_key(items[r.index])))
    return [(items[r.index], r.score) for r in ranked_sorted if r.score >= tau]


async def rerank_fail_open(
    rerank: Callable[[str, list[str]], Awaitable[list[RerankResult]]],
    query: str,
    documents: Sequence[str],
    *,
    timeout_s: float,
    on_unavailable: Callable[[BaseException], object],
) -> list[RerankResult] | None:
    """呼叫 *rerank*；服務不可用或超過 *timeout_s* 時回 None，由呼叫端沿用原排序。

    該例外交給 *on_unavailable*（記日誌）。其他例外照常往上拋：那是程式錯誤，不是服務不可用。
    """
    try:
        return await asyncio.wait_for(rerank(query, list(documents)), timeout=timeout_s)
    except (RerankUnavailableError, TimeoutError) as exc:
        on_unavailable(exc)
        return None

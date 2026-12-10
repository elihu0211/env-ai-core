"""RAG 精排階段：cross-encoder 精排的值型別、錯誤與分數排序過濾。

`RerankResult` 故意不放進任何 Port 定義裡：`filter_by_rerank_score` 在型別標註上依賴它，
若 `RerankResult` 定義在消費端自己的 Port 模組，這裡就得反向 import 那個模組。

各呼叫端的降級策略不必統一——有些精排不可用時沿用原排序（fail-open，經 `rerank_fail_open`），
有些攔更寬的例外並自行記錄降級原因；這些策略留給呼叫端決定，本模組只提供機制。
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

DEFAULT_RERANK_TIMEOUT_S = 20.0


class RerankUnavailableError(RuntimeError):
    """Raised when the rerank service is unreachable, timed out, or returns an error.

    `retryable` 只在「換一個時間點同一個請求就可能成功」時為真：推論閘門等不到 slot 的 503（背壓），
    以及連線被拒或重置這類暫時的傳輸錯誤。逾時不算——已經等滿 timeout，再來一次只會讓使用者多等一個 timeout。
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class RerankResult:
    """One reranked candidate: its position in the input list plus the relevance score.

    `index` refers to the position of the candidate in the `documents` list passed to
    `rerank()`, so callers can map the reranked order back onto their own objects
    (e.g. a document chunk) without the Port needing to know those types.
    """

    index: int
    score: float


def filter_by_rerank_score[T](
    items: Sequence[T],
    ranked: Sequence[RerankResult],
    *,
    tau: float,
    tiebreak_key: Callable[[T], str],
) -> list[tuple[T, float]]:
    """依 rerank 分數排序、濾掉 score < tau 的候選，回傳依分數遞減排列的 (item, score)。

    同分時 rerank server 回傳序不保證穩定，補 ``tiebreak_key`` 次級鍵定序（同題每次
    結果一致）。純函式；呼叫端傳入自己的 item 重建邏輯（dataclass replace / dict
    spread / 直接使用原物件），此函式不需要知道 T 的實際型別。新的精排呼叫端要排序或過濾
    分數時用這一份，勿各自手刻。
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
    """精排；服務不可用（`RerankUnavailableError`）或超過 `timeout_s` 時回 None，交給呼叫端沿用原排序。

    `rerank` 是消費端 RerankPort 的 `rerank` 方法（傳函式不傳 port：本模組被消費端的 port 定義引用，
    反向 import 會成環）。

    `on_unavailable` 收到該例外（呼叫端記自己的日誌事件）。其他例外照常往上拋：那是程式錯誤，不是服務不可用。
    """
    try:
        return await asyncio.wait_for(rerank(query, list(documents)), timeout=timeout_s)
    except (RerankUnavailableError, TimeoutError) as exc:
        on_unavailable(exc)
        return None

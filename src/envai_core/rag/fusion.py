"""RAG 融合階段：Reciprocal Rank Fusion（Cormack et al., 2009）。

各通道名次從 1 起，分數 Σ w／(k + rank)，k＝`RRF_K`。一個系統裡所有做 RRF 融合的地方
（SQL 端寫死同一個 k、Python 端呼叫 `rrf_scores`）都該共用這一個 k，不要各自定義——
融合參數不一致會讓「同一套檢索邏輯」在不同路徑給出不可比較的排序。
"""

from collections.abc import Hashable, Iterable, Mapping, Sequence
from itertools import repeat
from typing import Final

RRF_K: Final = 60


def rrf_scores[K: Hashable](
    rankings: Iterable[Sequence[K]],
    *,
    weights: Sequence[float] | None = None,
    k: int = RRF_K,
    initial: Mapping[K, float] | None = None,
) -> dict[K, float]:
    """各通道名次融合成分數；回傳的 dict 依鍵首次出現的順序排列（未排序）。

    `weights` 與 `rankings` 一一對應，省略時每路為 1。`initial` 是名次以外的加分（如點名釘選），
    先放進分數再依通道順序累加，與 SQL 的加總順序一致。同一路重複出現的鍵每次都累加。
    """
    scores: dict[K, float] = dict(initial or {})
    channel_weights: Iterable[float] = repeat(1.0) if weights is None else weights
    for ranking, weight in zip(rankings, channel_weights, strict=weights is not None):
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + weight / (k + rank)
    return scores

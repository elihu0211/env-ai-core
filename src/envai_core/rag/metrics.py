"""RAG 評估階段：檢索排序指標（名次從 1 起）。

「相關」由呼叫端的判準決定（例如片段命中、分級相關性增益），這裡只算數：
第一個相關名次、Hit@K、MRR、nDCG。各評估工具共用這一份，不各寫一份。

沒有任何相關候選時：`first_relevant_rank` 回 None；`ndcg` 回 None（比值無定義，不是 0 分，混進平均會把
「排序很差」與「量不到」混為一談）。MRR 把 None 當 0 計入分母。
"""

import math
from collections.abc import Callable, Iterable, Sequence


def first_relevant_rank[T](ranked: Iterable[T], is_relevant: Callable[[T], object]) -> int | None:
    """第一個相關候選的名次；名次照原始位置算（不相關或重複的候選也占名次）。"""
    for rank, item in enumerate(ranked, start=1):
        if is_relevant(item):
            return rank
    return None


def hit_at(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def hits_at(ranks: Iterable[int | None], k: int) -> int:
    """前 k 名內有相關候選的題數。"""
    return sum(1 for r in ranks if hit_at(r, k))


def reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float | None:
    """MRR；沒有題目時為 None。"""
    if not ranks:
        return None
    return sum(reciprocal_rank(r) for r in ranks) / len(ranks)


def dcg(gains: Sequence[float]) -> float:
    return sum(g / math.log2(rank + 1) for rank, g in enumerate(gains, start=1))


def ndcg(gains: Sequence[float]) -> float | None:
    """nDCG（`gains` 依名次排列，長度即 k）；沒有任何相關候選時為 None。"""
    ideal = dcg(sorted(gains, reverse=True))
    if ideal == 0:
        return None
    return dcg(gains) / ideal
